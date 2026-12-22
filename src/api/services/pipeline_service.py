# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Pipeline Orchestration Service
# ==============================================================================
# Fichier: src/api/services/pipeline_service.py
# Description: Cable le pipeline complet depuis l'API :
#                - Planification : ArchitectAgent analyse la spec YAML et
#                  produit un DAG de taches.
#                - Execution : WorkflowEngine execute le DAG avec les agents.
#                - Synchronisation : GitSyncManager versionne les artefacts.
#
# Ce module comble les deux manques identifies dans les specs F35/F36 :
#   F35 : `create_project` doit amorcer le pipeline (ArchitectAgent +
#         WorkflowEngine), pas seulement persister en base.
#   F36 : l'approbation humaine d'une tache doit declencher la
#         synchronisation Git via GitSyncManager.
# ==============================================================================

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.templates.architect_agent import ArchitectAgent
from src.core.exceptions import PipelineError
from src.core.structured_logger import LogCategory, LogLevel, StructuredLogger
from src.git.git_sync_manager import GitSyncManager
from src.models.project import ProjectModel, ProjectStatus
from src.models.task import TaskModel, TaskPriority, TaskState, TaskType
from src.orchestration.workflow_engine import (
    TaskExecutionStatus,
    WorkflowEngine,
    WorkflowStatus,
)

_logger = StructuredLogger(
    component_name="PipelineService",
    log_level=LogLevel.INFO,
)


# ==============================================================================
# MODELES DE RESULTAT
# ==============================================================================

@dataclass
class PlanningResult:
    """Resultat de la phase de planification (ArchitectAgent)."""

    success: bool
    project_id: str
    workflow_id: Optional[str] = None
    tasks_created: List[str] = field(default_factory=list)
    skills_required: List[str] = field(default_factory=list)
    missing_skills: List[str] = field(default_factory=list)
    complexity_score: float = 0.0
    estimated_duration: float = 0.0
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "project_id": self.project_id,
            "workflow_id": self.workflow_id,
            "tasks_created": self.tasks_created,
            "tasks_count": len(self.tasks_created),
            "skills_required": self.skills_required,
            "missing_skills": self.missing_skills,
            "complexity_score": self.complexity_score,
            "estimated_duration": self.estimated_duration,
            "error": self.error,
        }


@dataclass
class ExecutionResult:
    """Resultat de la phase d'execution (WorkflowEngine)."""

    success: bool
    workflow_id: str
    status: str
    completed: int = 0
    failed: int = 0
    total: int = 0
    duration: float = 0.0
    error: Optional[str] = None
    #: Resultats individuels par tache (`task_id` -> resultat de l'agent)
    task_results: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "workflow_id": self.workflow_id,
            "status": self.status,
            "completed": self.completed,
            "failed": self.failed,
            "total": self.total,
            "duration": self.duration,
            "error": self.error,
            "tasks_with_result": len(self.task_results),
        }


@dataclass
class SyncResult:
    """Resultat de la phase de synchronisation Git."""

    success: bool
    committed: bool = False
    commit_hash: Optional[str] = None
    files: List[str] = field(default_factory=list)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "committed": self.committed,
            "commit_hash": self.commit_hash,
            "files": self.files,
            "error": self.error,
        }


# ==============================================================================
# SERVICE
# ==============================================================================

class PipelineService:
    """
    Orchestre le cycle complet d'un projet.

    Enchaine les trois phases du pipeline :

      1. `plan_project()`  : ArchitectAgent lit la spec YAML et cree les
                             taches (DAG) en base.
      2. `run_workflow()`  : WorkflowEngine execute le DAG avec les agents.
      3. `sync_task_artifacts()` : GitSyncManager commite les artefacts
                             produits apres validation humaine.

    Le service est sans etat persistant : il construit ses composants a
    chaque appel, ce qui permet de l'utiliser depuis des `BackgroundTasks`
    FastAPI sans partager de session SQLAlchemy entre requetes.
    """

    #: Mapping type de tache du DAG -> agent executeur
    AGENT_BY_TASK_TYPE: Dict[str, str] = {
        "contract_generation": "developer",
        "test_generation": "tester",
        "security_audit": "security",
        "formal_verification": "security",
        "review": "reviewer",
        "deployment": "deployer",
        "documentation": "developer",
        "optimization": "developer",
        "analysis": "architect",
        "custom": "developer",
    }

    def __init__(
        self,
        architect_agent: Optional[ArchitectAgent] = None,
        git_sync_manager: Optional[GitSyncManager] = None,
        max_parallel: int = 4,
    ):
        """
        Initialise le service.

        Args:
            architect_agent: Agent architecte (cree si absent).
            git_sync_manager: Gestionnaire Git (cree si absent).
            max_parallel: Nombre de taches executees en parallele.
        """
        self._architect = architect_agent
        self._git = git_sync_manager
        self._max_parallel = max_parallel

        #: Registre des dernieres executions, indexe par workflow_id.
        #: Permet a `GET /workflows/{id}` de repondre sans re-executer.
        self._executions: Dict[str, ExecutionResult] = {}

    def get_execution(self, workflow_id: str) -> Optional[ExecutionResult]:
        """
        Retourne le dernier resultat connu d'un workflow.

        Args:
            workflow_id: Identifiant du workflow.

        Returns:
            Optional[ExecutionResult]: Resultat, ou None si inconnu.
        """
        return self._executions.get(workflow_id)

    def list_executions(self, limit: int = 20) -> List[ExecutionResult]:
        """
        Retourne les dernieres executions (les plus recentes d'abord).

        Args:
            limit: Nombre maximal d'entrees.

        Returns:
            List[ExecutionResult]: Executions connues.
        """
        return list(self._executions.values())[-limit:][::-1]

    # -------------------------------------------------------------------------
    # ACCESSEURS PARESSEUX
    # -------------------------------------------------------------------------

    @property
    def architect(self) -> ArchitectAgent:
        """Agent architecte, instancie a la demande."""
        if self._architect is None:
            self._architect = ArchitectAgent(agent_id="architect")
        return self._architect

    @property
    def git(self) -> GitSyncManager:
        """Gestionnaire Git, instancie a la demande."""
        if self._git is None:
            self._git = GitSyncManager()
        return self._git

    # -------------------------------------------------------------------------
    # PHASE 1 : PLANIFICATION (ArchitectAgent)
    # -------------------------------------------------------------------------

    async def plan_project(
        self,
        project_id: str,
        spec_yaml: str,
        project_name: str = "Unnamed Project",
        session: Optional[AsyncSession] = None,
        persist: bool = True,
    ) -> PlanningResult:
        """
        Analyse la specification et produit le DAG des taches.

        Args:
            project_id: ID du projet.
            spec_yaml: Contenu YAML de la specification.
            project_name: Nom du projet.
            session: Session SQLAlchemy pour persister les taches.
            persist: Si True, cree les `TaskModel` en base.

        Returns:
            PlanningResult: Taches creees et metadonnees de planification.
        """
        _logger.log_info(
            "Planning project",
            event="plan_start",
            project_id=project_id,
        )

        try:
            result = await self.architect.execute_task({
                "yaml_content": spec_yaml,
                "project_id": project_id,
                "project_name": project_name,
            })
        except Exception as exc:
            _logger.log_error(
                "Planning failed",
                exc,
                "plan_failed",
                project_id=project_id,
            )
            return PlanningResult(
                success=False,
                project_id=project_id,
                error=f"{type(exc).__name__}: {exc}",
            )

        if result.get("status") != "success":
            return PlanningResult(
                success=False,
                project_id=project_id,
                error=result.get("error", "ArchitectAgent returned a non-success status"),
            )

        dag: List[Dict[str, Any]] = result.get("dag", [])
        workflow_id = f"wf_{project_id}_{uuid.uuid4().hex[:8]}"
        created: List[str] = []

        if persist and session is not None:
            created = await self._persist_dag(
                session=session,
                project_id=project_id,
                dag=dag,
            )

        planning = PlanningResult(
            success=True,
            project_id=project_id,
            workflow_id=workflow_id,
            tasks_created=created,
            skills_required=result.get("skills_required", []),
            missing_skills=result.get("missing_skills", []),
            complexity_score=float(result.get("complexity_score", 0.0) or 0.0),
            estimated_duration=float(result.get("estimated_duration", 0.0) or 0.0),
        )

        _logger.log_info(
            "Planning complete",
            event="plan_complete",
            project_id=project_id,
            tasks_count=len(created),
            workflow_id=workflow_id,
        )
        return planning

    async def _persist_dag(
        self,
        session: AsyncSession,
        project_id: str,
        dag: List[Dict[str, Any]],
    ) -> List[str]:
        """
        Cree les `TaskModel` correspondant au DAG.

        Args:
            session: Session SQLAlchemy active.
            project_id: ID du projet proprietaire.
            dag: Noeuds de taches produits par l'ArchitectAgent.

        Returns:
            List[str]: IDs des taches creees.
        """
        created: List[str] = []
        # Correspondance `dag_task_id` -> id UUID de la tache persistee,
        # necessaire pour remapper les dependances du DAG.
        id_map: Dict[str, str] = {}

        # --- Passe 1 : creation des taches (sans dependances) ---
        pending: List[tuple[TaskModel, Dict[str, Any]]] = []
        for node in dag:
            # L'ArchitectAgent produit task_id ; la base attend un UUID libre
            dag_task_id = str(node.get("task_id") or node.get("id") or uuid.uuid4().hex)
            task_id = str(uuid.uuid4())
            id_map[dag_task_id] = task_id

            # Mapping du type de tache vers l'enum TaskType du modele
            raw_type = node.get("task_type") or node.get("type") or "custom"
            if hasattr(raw_type, "value"):
                raw_type = raw_type.value
            try:
                task_type = TaskType(str(raw_type).lower())
            except ValueError:
                task_type = TaskType.CUSTOM

            task = TaskModel(
                id=task_id,
                project_id=project_id,
                name=node.get("name") or f"Task {dag_task_id}",
                description=node.get("description") or "",
                task_type=task_type,
                skill_id=(node.get("skills_required") or [None])[0],
                parameters=node.get("parameters") or {},
                dependencies=[],
                priority=TaskPriority.NORMAL,
                max_retries=3,
                requires_human_validation=True,
                metadata={
                    "dag_task_id": dag_task_id,
                    "assigned_agent": node.get("assigned_agent"),
                    "estimated_duration": node.get("estimated_duration", 0.0),
                    "skills_required": node.get("skills_required", []),
                },
            )
            session.add(task)
            pending.append((task, node))
            created.append(task_id)

        # --- Passe 2 : remappage des dependances vers les UUID persistes ---
        for task, node in pending:
            mapped: List[str] = []
            for dep in node.get("dependencies") or []:
                mapped.append(id_map.get(str(dep), str(dep)))
            task.dependencies = mapped

        # Mise a jour du compteur de taches du projet
        project_result = await session.execute(
            select(ProjectModel).where(ProjectModel.id == project_id)
        )
        project = project_result.scalar_one_or_none()
        if project is not None:
            project.task_count = (project.task_count or 0) + len(created)

        await session.commit()
        return created

    # -------------------------------------------------------------------------
    # PHASE 2 : EXECUTION (WorkflowEngine)
    # -------------------------------------------------------------------------

    async def run_workflow(
        self,
        workflow_id: str,
        agents: Optional[Dict[str, Any]] = None,
        tasks: Optional[List[Dict[str, Any]]] = None,
    ) -> ExecutionResult:
        """
        Execute un DAG avec le WorkflowEngine.

        Args:
            workflow_id: Identifiant du workflow.
            agents: Agents disponibles, indexes par agent_id.
            tasks: Taches a executer. Si None, le workflow est cree vide.

        Returns:
            ExecutionResult: Bilan d'execution.
        """
        # Bus d'evenements partage : les evenements du moteur sont relayes
        # vers le WebSocket par l'EventBridge (dashboard temps reel).
        bus = None
        try:
            from src.communication.event_bridge import get_event_bus

            bus = await get_event_bus()
        except Exception as exc:
            _logger.log_warning(
                f"Event bus unavailable, workflow events will not reach WebSocket: {exc}",
                event="event_bus_unavailable",
                workflow_id=workflow_id,
            )

        engine = WorkflowEngine(
            agents=agents or {},
            max_parallel=self._max_parallel,
            bus=bus,
        )

        for task in tasks or []:
            engine.add_task(
                task_id=task["task_id"],
                agent_id=task.get("agent_id", "developer"),
                action=task.get("action", "execute_task"),
                parameters=task.get("parameters") or {},
                dependencies=task.get("dependencies") or [],
                priority=int(task.get("priority", 5)),
            )

        started = datetime.now(timezone.utc)
        try:
            await engine.start(workflow_id=workflow_id)
        except Exception as exc:
            _logger.log_error(
                "Workflow execution failed",
                exc,
                "workflow_failed",
                workflow_id=workflow_id,
            )
            return ExecutionResult(
                success=False,
                workflow_id=workflow_id,
                status="failed",
                error=f"{type(exc).__name__}: {exc}",
            )
        finally:
            try:
                await engine.stop()
            except Exception:
                pass

        duration = (datetime.now(timezone.utc) - started).total_seconds()
        status = engine.get_status()

        # `get_status()` expose `completed_tasks` / `total_tasks` (pas
        # `completed_count` / `total_count`) : on lit les cles reellement
        # produites par le moteur, avec repli sur les anciennes.
        completed = status.get("completed_tasks", status.get("completed_count", 0))
        total = status.get("total_tasks", status.get("total_count", 0))
        failed = status.get("failed_count", max(0, int(total or 0) - int(completed or 0)))

        raw_status = status.get("status")
        raw_value = getattr(raw_status, "value", raw_status)

        execution = ExecutionResult(
            success=raw_value == WorkflowStatus.COMPLETED.value,
            workflow_id=workflow_id,
            status=str(raw_value),
            completed=int(completed or 0),
            failed=int(failed or 0),
            total=int(total or 0),
            duration=duration,
            task_results=self._collect_task_results(engine),
        )

        _logger.log_info(
            "Workflow finished",
            event="workflow_complete",
            workflow_id=workflow_id,
            completed=execution.completed,
            failed=execution.failed,
        )
        self._executions[workflow_id] = execution
        return execution

    @staticmethod
    def _collect_task_results(engine: Any) -> Dict[str, Any]:
        """
        Extrait les resultats individuels des taches d'un WorkflowEngine.

        Args:
            engine: Instance de WorkflowEngine apres execution.

        Returns:
            Dict[str, Any]: `task_id` -> resultat de l'agent.
        """
        results: Dict[str, Any] = {}
        execution = getattr(engine, "execution", None)
        tasks = getattr(execution, "tasks", None) or {}
        for task_id, task in tasks.items():
            result = getattr(task, "result", None)
            if result is not None:
                results[task_id] = result
        return results

    async def run_agent(
        self,
        agent_id: str,
        agent: Any,
        task_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Execute une tache unique sur un agent (equivalent WorkflowEngine 1 tache).

        Utile pour les endpoints synchrones qui veulent un resultat immediat
        sans creer un workflow complet.

        Args:
            agent_id: Identifiant de l'agent (traçabilite).
            agent: Instance de l'agent (`execute_task` attendu).
            task_data: Donnees de la tache.

        Returns:
            Dict[str, Any]: Resultat de l'agent, enrichi du statut.
        """
        try:
            result = await agent.execute_task(task_data)
            return {
                "status": "success",
                "agent_id": agent_id,
                "result": result,
            }
        except Exception as exc:
            _logger.log_error(
                "Agent execution failed",
                exc,
                "agent_failed",
                agent_id=agent_id,
            )
            return {
                "status": "failed",
                "agent_id": agent_id,
                "error": f"{type(exc).__name__}: {exc}",
            }

    # -------------------------------------------------------------------------
    # PHASE 3 : SYNCHRONISATION GIT (GitSyncManager)
    # -------------------------------------------------------------------------

    async def sync_task_artifacts(
        self,
        task: TaskModel,
        project: Optional[ProjectModel] = None,
        commit: bool = True,
        push: bool = False,
    ) -> SyncResult:
        """
        Versionne les artefacts produits par une tache validee.

        Args:
            task: Tache validee (les artefacts sont lus dans `task.result`).
            project: Projet parent (pour le message de commit).
            commit: Creer un commit Git.
            push: Pousser le commit vers le remote.

        Returns:
            SyncResult: Bilan de la synchronisation.
        """
        workspace = Path(self.git.workspace_path)
        written: List[str] = []

        try:
            written = self.write_artifacts(task=task, project=project)
        except Exception as exc:
            _logger.log_error(
                "Artifact write failed",
                exc,
                "artifact_write_failed",
                task_id=task.id,
            )
            return SyncResult(success=False, error=f"{type(exc).__name__}: {exc}")

        if not written:
            _logger.log_warning(
                "No artifacts to sync",
                event="sync_no_artifacts",
                task_id=task.id,
            )
            return SyncResult(success=True, committed=False, files=[])

        if not commit:
            return SyncResult(success=True, committed=False, files=written)

        message = self._commit_message(task=task, project=project)
        try:
            commit_hash = self.git.commit(
                repo_path=workspace,
                message=message,
                all_files=True,
            )
        except Exception as exc:
            _logger.log_error(
                "Git commit failed",
                exc,
                "git_commit_failed",
                task_id=task.id,
            )
            return SyncResult(
                success=False,
                committed=False,
                files=written,
                error=f"{type(exc).__name__}: {exc}",
            )

        result = SyncResult(
            success=True,
            committed=True,
            commit_hash=commit_hash if isinstance(commit_hash, str) else None,
            files=written,
        )

        if push:
            try:
                self.git.push(repo_path=workspace)
            except Exception as exc:
                # Le commit est fait : le push peut echouer sans invalider le sync
                result.error = f"push failed: {type(exc).__name__}: {exc}"

        _logger.log_info(
            "Artifacts synced",
            event="sync_complete",
            task_id=task.id,
            files_count=len(written),
        )
        return result

    def write_artifacts(
        self,
        task: TaskModel,
        project: Optional[ProjectModel] = None,
    ) -> List[str]:
        """
        Ecrit les artefacts d'une tache dans le workspace.

        Un artefact est une entree `{path, content}` de `task.result`.
        Les chemins sont normalises pour rester confines au workspace.

        Args:
            task: Tache source.
            project: Projet parent (utilise pour le sous-dossier).

        Returns:
            List[str]: Chemins relatifs ecrits.
        """
        workspace = Path(self.git.workspace_path)
        bucket = (project.name if project is not None and project.name else task.project_id)
        root = workspace / _safe_slug(bucket)
        root.mkdir(parents=True, exist_ok=True)

        written: List[str] = []
        for path, content in _iter_artifacts(task.result):
            target = (root / path).resolve()
            # Empeche toute ecriture hors du workspace (path traversal)
            if workspace.resolve() not in target.parents and target.parent != workspace.resolve():
                _logger.log_warning(
                    "Artifact path rejected",
                    event="artifact_path_rejected",
                    task_id=task.id,
                    path=path,
                )
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            written.append(str(target.relative_to(workspace.resolve())))

        return written

    @staticmethod
    def _commit_message(task: TaskModel, project: Optional[ProjectModel] = None) -> str:
        """Construit le message de commit pour une tache validee."""
        project_name = project.name if project is not None else task.project_id
        return f"pipeline({project_name}): artefacts de la tache {task.name} [{task.id}]"

    # -------------------------------------------------------------------------
    # UTILITAIRES
    # -------------------------------------------------------------------------

    @classmethod
    def resolve_agent_id(cls, task_type: Any) -> str:
        """
        Determine l'agent executeur d'un type de tache.

        Args:
            task_type: `TaskType` ou son nom.

        Returns:
            str: Identifiant de l'agent.
        """
        raw = getattr(task_type, "value", task_type)
        return cls.AGENT_BY_TASK_TYPE.get(str(raw).lower(), "developer")

    def build_workflow_tasks(
        self,
        tasks: List[TaskModel],
        id_map: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Convertit des `TaskModel` en taches executables par le WorkflowEngine.

        Args:
            tasks: Taches persistees.
            id_map: Correspondance `dag_task_id` -> `TaskModel.id` pour
                remapper les dependances du DAG.

        Returns:
            List[Dict[str, Any]]: Taches au format WorkflowEngine.
        """
        normalized = {t.id: t for t in tasks}
        if id_map:
            for dag_id, db_id in id_map.items():
                if db_id in normalized:
                    normalized[dag_id] = normalized[db_id]

        workflow_tasks: List[Dict[str, Any]] = []
        for task in tasks:
            dependencies = []
            for dep in task.dependencies or []:
                target = normalized.get(dep)
                dependencies.append(target.id if target is not None else dep)

            workflow_tasks.append({
                "task_id": task.id,
                "agent_id": self.resolve_agent_id(task.task_type),
                "action": "execute_task",
                "parameters": {
                    "task_id": task.id,
                    "project_id": task.project_id,
                    "name": task.name,
                    "description": task.description,
                    **(task.parameters or {}),
                },
                "dependencies": dependencies,
                "priority": _priority_to_int(task.priority),
            })
        return workflow_tasks

    # -------------------------------------------------------------------------
    # PHASE 2bis : INSTANCIATION DES AGENTS
    # -------------------------------------------------------------------------

    def build_agents(
        self,
        roles: Optional[List[str]] = None,
        llm_client: Any = None,
        knowledge_base: Any = None,
    ) -> Dict[str, Any]:
        """
        Instancie les agents du pipeline via l'`AgentFactory`.

        Crée un agent par rôle requis, indexé par identifiant de rôle
        (`developer`, `tester`, `security`...). Ces identifiants sont ceux
        produits par `resolve_agent_id()`.

        Args:
            roles: Rôles à instancier. Par défaut, tous ceux utilisés par
                `AGENT_BY_TASK_TYPE`.
            llm_client: Client LLM partagé (optionnel).
            knowledge_base: Base de connaissances partagée (optionnelle).

        Returns:
            Dict[str, Any]: Agents indexés par rôle.
        """
        from src.agents.factory.agent_factory import AgentFactory
        from src.agents.factory.skill_registry import SkillRegistry

        roles = roles or sorted(set(self.AGENT_BY_TASK_TYPE.values()))
        registry = SkillRegistry()
        factory = AgentFactory(
            registry=registry,
            llm_client=llm_client,
            knowledge_base=knowledge_base,
            cache_enabled=False,
        )

        agents: Dict[str, Any] = {}
        for role in roles:
            try:
                agents[role] = factory.create_agent(
                    agent_id=role,
                    role_name=role,
                    skill_ids=[],
                    skip_validation=True,
                )
            except Exception as exc:
                _logger.log_warning(
                    f"Agent '{role}' could not be created: {exc}",
                    event="agent_creation_failed",
                    role=role,
                )

        _logger.log_info(
            "Agents instantiated",
            event="agents_built",
            roles=sorted(agents),
        )
        return agents

    async def execute_project(
        self,
        project_id: str,
        session: Optional[AsyncSession] = None,
        llm_client: Any = None,
        agents: Optional[Dict[str, Any]] = None,
    ) -> ExecutionResult:
        """
        Exécute les tâches persistées d'un projet (pipeline complet).

        Enchaîne :
          1. Lecture des `TaskModel` du projet.
          2. Instanciation des agents nécessaires (si non fournis).
          3. Conversion en tâches WorkflowEngine.
          4. Exécution du DAG.
          5. Mise à jour du statut des tâches en base.

        Args:
            project_id: Identifiant du projet.
            session: Session SQLAlchemy (requise pour lire/écrire les tâches).
            llm_client: Client LLM partagé (optionnel).
            agents: Agents pré-instanciés (optionnel).

        Returns:
            ExecutionResult: Bilan d'exécution.
        """
        if session is None:
            return ExecutionResult(
                success=False,
                workflow_id=f"wf_{project_id}",
                status="failed",
                error="A session is required to execute a project",
            )

        tasks = await self._load_project_tasks(session, project_id)
        if not tasks:
            _logger.log_warning(
                "No tasks to execute",
                event="execute_no_tasks",
                project_id=project_id,
            )
            return ExecutionResult(
                success=True,
                workflow_id=f"wf_{project_id}",
                status="empty",
                total=0,
            )

        # Agents : instanciation a la demande pour les rôles réellement requis
        if agents is None:
            required = sorted({self.resolve_agent_id(t.task_type) for t in tasks})
            agents = self.build_agents(roles=required, llm_client=llm_client)

        workflow_tasks = self.build_workflow_tasks(tasks)
        workflow_id = f"wf_{project_id}"

        result = await self.run_workflow(
            workflow_id=workflow_id,
            agents=agents,
            tasks=workflow_tasks,
        )

        await self._update_task_states(session, workflow_id, result)
        return result

    async def _load_project_tasks(
        self,
        session: AsyncSession,
        project_id: str,
    ) -> List[TaskModel]:
        """Charge les tâches d'un projet, triées par date de création."""
        from sqlalchemy import select

        result = await session.execute(
            select(TaskModel)
            .where(TaskModel.project_id == project_id)
            .order_by(TaskModel.created_at)
        )
        return list(result.scalars().all())

    async def _update_task_states(
        self,
        session: AsyncSession,
        workflow_id: str,
        result: ExecutionResult,
    ) -> None:
        """
        Reporte le bilan d'exécution sur les tâches persistées.

        Une exécution globale réussie marque les tâches `SUCCESS` non
        terminales ; un échec global les marque `FAILED`. Les tâches en
        attente de validation humaine restent dans cet état.
        """
        from sqlalchemy import select

        project_id = workflow_id.removeprefix("wf_")
        tasks = await self._load_project_tasks(session, project_id)

        from src.persistence.models_orm import Artifact

        for task in tasks:
            # Persiste le resultat produit par l'agent (utilise par le diff
            # et le HITL). Sans cela, le resultat ne vivait qu'en memoire.
            task_result = result.task_results.get(task.id)
            if task_result is not None and task.result is None:
                task.result = task_result

            # Persiste les artefacts (code, tests, documentation) en base pour
            # que /api/artifacts et le diff les retrouvent.
            self._persist_artifacts(session, task)

            if task.state == TaskState.WAITING_HUMAN_VALIDATION:
                continue
            if result.success:
                if task.state not in (TaskState.SUCCESS, TaskState.FAILED):
                    task.state = TaskState.SUCCESS
            else:
                if task.state not in (TaskState.SUCCESS,):
                    task.state = TaskState.FAILED

        await session.commit()

    def _persist_artifacts(self, session: AsyncSession, task: TaskModel) -> List[Any]:
        """
        Cree les lignes `Artifact` correspondant au resultat d'une tache.

        Le type est deduit du chemin (`test/` -> test, `.sol` -> solidity,
        `.md` -> doc, ...) car la contrainte SQL `chk_artifact_type` n'accepte
        qu'un jeu de valeurs ferme.

        Args:
            session: Session SQLAlchemy active.
            task: Tache dont on persiste les artefacts.

        Returns:
            List[Any]: Lignes `Artifact` ajoutees a la session.
        """
        from src.persistence.models_orm import Artifact

        if not isinstance(task.result, dict):
            return []

        created: List[Any] = []
        for path, content in _iter_artifacts(task.result):
            artifact = Artifact(
                task_id=task.id,
                project_id=task.project_id,
                type=_artifact_type_for_path(path),
                name=path,
                content=content,
                meta_data={"path": path},
            )
            session.add(artifact)
            created.append(artifact)

        if created:
            _logger.log_debug(
                f"Persisted {len(created)} artifact(s) for task {task.id}",
                event="artifacts_persisted",
                task_id=task.id,
                count=len(created),
            )
        return created

    # -------------------------------------------------------------------------
    # PHASE 2ter : EXECUTION D'UNE TACHE UNIQUE
    # -------------------------------------------------------------------------


# ==============================================================================
# FONCTIONS UTILITAIRES
# ==============================================================================

def _safe_slug(value: str) -> str:
    """Transforme une chaine en nom de dossier sur."""
    cleaned = "".join(c if c.isalnum() or c in "-_." else "_" for c in str(value))
    return cleaned.strip("._") or "project"


def _artifact_type_for_path(path: str) -> str:
    """
    Deduit le type d'artefact (contraint par `chk_artifact_type`) d'un chemin.

    La contrainte SQL n'accepte que : solidity, test, doc, abi, bytecode,
    config, report, other.

    Args:
        path: Chemin relatif de l'artefact.

    Returns:
        str: Type d'artefact valide.
    """
    lowered = str(path).lower()
    if lowered.startswith("test/") or lowered.endswith(".t.sol"):
        return "test"
    if "report" in lowered or lowered.endswith(".pdf"):
        return "report"
    if lowered.endswith(".md"):
        return "doc"
    if lowered.endswith(".sol"):
        return "solidity"
    if lowered.endswith((".rst", ".txt")):
        return "doc"
    if lowered.endswith(".json") and "abi" in lowered:
        return "abi"
    if lowered.endswith((".yaml", ".yml", ".toml", ".ini", ".cfg")):
        return "config"
    if lowered.endswith((".bin", ".hex")):
        return "bytecode"
    return "other"


def _priority_to_int(priority: Any) -> int:
    """Convertit une priorite applicative en entier 1-10 pour le moteur."""
    mapping = {"low": 2, "normal": 5, "high": 8, "critical": 10, "urgent": 10}
    raw = getattr(priority, "value", priority)
    if isinstance(raw, int):
        return raw
    return mapping.get(str(raw).lower(), 5)


def _iter_artifacts(result: Any):
    """
    Itère sur les paires `(chemin, contenu)` d'un resultat de tache.

    Formats acceptes :
        {"artifacts": {"contracts/Token.sol": "...", ...}}
        {"artifacts": [{"path": "...", "content": "..."}, ...]}
        {"contract_code": "..."}  -> contracts/generated.sol

    Yields:
        Tuple[str, str]: chemin relatif, contenu texte.
    """
    if not isinstance(result, dict):
        return

    raw = result.get("artifacts")
    if isinstance(raw, dict):
        for path, content in raw.items():
            if isinstance(content, str):
                yield str(path), content
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("path") and isinstance(item.get("content"), str):
                yield str(item["path"]), item["content"]

    # Champs de commodite produits par Developer/Tester agents
    shortcuts = {
        "code": "contracts/generated.sol",
        "contract_code": "contracts/generated.sol",
        "solidity_code": "contracts/generated.sol",
        "test_code": "test/generated.t.sol",
        "tests": "test/generated.t.sol",
        "documentation": "docs/generated.md",
    }
    existing = set()
    if isinstance(raw, dict):
        existing = set(raw)
    for field_name, default_path in shortcuts.items():
        value = result.get(field_name)
        if isinstance(value, str) and value.strip() and default_path not in existing:
            yield default_path, value


# ==============================================================================
# SINGLETON PARTAGE (utilise par les routers)
# ==============================================================================

pipeline_service = PipelineService()


__all__ = [
    "PipelineService",
    "PlanningResult",
    "ExecutionResult",
    "SyncResult",
    "pipeline_service",
]