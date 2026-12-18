"""Tests de non-regression du cablage pipeline (F35) et Git (F36).

Ces tests verifient le service sans dependre de PostgreSQL : ils couvrent
la logique pure (resolution d'agents, ecriture d'artefacts, conversion de
taches) et l'integration ArchitectAgent -> DAG.
"""

import asyncio
from pathlib import Path

import pytest

from src.api.services.pipeline_service import (
    ExecutionResult,
    PipelineService,
    PlanningResult,
    SyncResult,
    _iter_artifacts,
    _priority_to_int,
    _safe_slug,
)

SPEC = """
name: DemoToken
chain: ethereum
tasks:
  - id: t1
    name: Generer le contrat
    type: contract_generation
  - id: t2
    name: Ecrire les tests
    type: test_generation
    depends_on: [t1]
"""


# =============================================================================
# F35 : planification via ArchitectAgent
# =============================================================================

class TestPlanning:
    """L'ArchitectAgent doit produire un DAG exploitable."""

    def test_plan_project_produit_un_workflow(self):
        service = PipelineService()
        result = asyncio.run(service.plan_project(
            project_id="p_test",
            spec_yaml=SPEC,
            project_name="DemoToken",
            session=None,
            persist=False,
        ))
        assert isinstance(result, PlanningResult)
        assert result.success is True
        assert result.workflow_id
        assert result.project_id == "p_test"

    def test_plan_project_spec_invalide_echoue_proprement(self):
        service = PipelineService()
        result = asyncio.run(service.plan_project(
            project_id="p_bad",
            spec_yaml="",
            project_name="Vide",
            session=None,
            persist=False,
        ))
        assert result.success is False
        assert result.error

    def test_architect_agent_cache_renvoie_le_dag(self):
        """Non-regression : un cache hit ne doit pas perdre `dag`/`status`."""
        service = PipelineService()
        first = asyncio.run(service.architect.execute_task({
            "yaml_content": SPEC, "project_id": "p_cache", "project_name": "D",
        }))
        second = asyncio.run(service.architect.execute_task({
            "yaml_content": SPEC, "project_id": "p_cache", "project_name": "D",
        }))
        assert first["status"] == "success"
        assert second["status"] == "success"
        assert len(second["dag"]) == len(first["dag"]) > 0


# =============================================================================
# Resolution agent <-> type de tache
# =============================================================================

class TestAgentResolution:

    @pytest.mark.parametrize("task_type,expected", [
        ("contract_generation", "developer"),
        ("test_generation", "tester"),
        ("security_audit", "security"),
        ("formal_verification", "security"),
        ("deployment", "deployer"),
        ("review", "reviewer"),
        ("documentation", "developer"),
        ("inconnu", "developer"),
    ])
    def test_resolve_agent_id(self, task_type, expected):
        assert PipelineService.resolve_agent_id(task_type) == expected


# =============================================================================
# F36 : ecriture d'artefacts et synchronisation
# =============================================================================

class _FakeTask:
    def __init__(self, result, name="Tache", project_id="p1"):
        self.id = "task_1"
        self.name = name
        self.project_id = project_id
        self.task_type = "contract_generation"
        self.priority = "normal"
        self.dependencies = []
        self.parameters = {}
        self.result = result


class _FakeProject:
    def __init__(self, name="DemoToken"):
        self.name = name


class TestArtifacts:

    def test_write_artifacts_depuis_dict(self, tmp_path):
        service = PipelineService()
        service._git = type("G", (), {"workspace_path": tmp_path})()
        task = _FakeTask({"artifacts": {"contracts/A.sol": "code"}})

        written = service.write_artifacts(task, _FakeProject())

        assert len(written) == 1
        assert (tmp_path / written[0]).read_text(encoding="utf-8") == "code"

    def test_write_artifacts_depuis_liste(self, tmp_path):
        service = PipelineService()
        service._git = type("G", (), {"workspace_path": tmp_path})()
        task = _FakeTask({"artifacts": [{"path": "a/b.md", "content": "doc"}]})

        written = service.write_artifacts(task, _FakeProject())

        assert len(written) == 1
        assert (tmp_path / written[0]).read_text(encoding="utf-8") == "doc"

    def test_write_artifacts_raccourcis(self, tmp_path):
        """Les champs contract_code / test_code creent des fichiers par defaut."""
        service = PipelineService()
        service._git = type("G", (), {"workspace_path": tmp_path})()
        task = _FakeTask({"contract_code": "sol", "test_code": "test"})

        written = service.write_artifacts(task, _FakeProject())

        assert len(written) == 2
        assert any("generated.sol" in w for w in written)
        assert any("generated.t.sol" in w for w in written)

    def test_write_artifacts_sans_artefact(self, tmp_path):
        service = PipelineService()
        service._git = type("G", (), {"workspace_path": tmp_path})()
        task = _FakeTask({"status": "success"})

        assert service.write_artifacts(task, _FakeProject()) == []

    def test_path_traversal_rejete(self, tmp_path):
        """Une tentative d'ecriture hors workspace doit etre ignoree."""
        service = PipelineService()
        service._git = type("G", (), {"workspace_path": tmp_path})()
        task = _FakeTask({"artifacts": {"../../evil.txt": "hack"}})

        written = service.write_artifacts(task, _FakeProject())

        assert written == []
        assert not (tmp_path.parent / "evil.txt").exists()


# =============================================================================
# Synchronisation Git (repo jetable)
# =============================================================================

class TestGitSync:

    def test_sync_sans_artefact_ne_commit_pas(self, tmp_path):
        import subprocess
        from src.git.git_sync_manager import GitSyncManager

        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        service = PipelineService()
        service._git = GitSyncManager(workspace_path=tmp_path, sign_commits=False)
        task = _FakeTask({"status": "success"})

        result = asyncio.run(service.sync_task_artifacts(task, _FakeProject()))

        assert isinstance(result, SyncResult)
        assert result.success is True
        assert result.committed is False
        assert result.files == []

    def test_sync_avec_artefacts_commit(self, tmp_path):
        import subprocess
        from src.git.git_sync_manager import GitSyncManager

        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=tmp_path, check=True)
        subprocess.run(["git", "config", "user.name", "T"], cwd=tmp_path, check=True)

        service = PipelineService()
        service._git = GitSyncManager(workspace_path=tmp_path, sign_commits=False)
        task = _FakeTask({"artifacts": {"contracts/T.sol": "code"}})

        result = asyncio.run(service.sync_task_artifacts(task, _FakeProject()))

        assert result.success is True
        assert result.committed is True
        assert result.commit_hash
        log = subprocess.run(
            ["git", "log", "--oneline"], cwd=tmp_path, capture_output=True, text=True
        ).stdout
        assert task.name in log


# =============================================================================
# Utilitaires
# =============================================================================

class TestHelpers:

    @pytest.mark.parametrize("value,expected", [
        ("low", 2), ("normal", 5), ("high", 8), ("critical", 10), (7, 7),
    ])
    def test_priority_to_int(self, value, expected):
        assert _priority_to_int(value) == expected

    def test_safe_slug(self):
        assert _safe_slug("Mon Projet/2026") == "Mon_Projet_2026"
        assert _safe_slug("") == "project"

    def test_iter_artifacts_gere_non_dict(self):
        assert list(_iter_artifacts(None)) == []
        assert list(_iter_artifacts("texte")) == []


# =============================================================================
# Modele de donnees des resultats
# =============================================================================

class TestResultModels:

    def test_planning_to_dict(self):
        r = PlanningResult(success=True, project_id="p", tasks_created=["a", "b"])
        d = r.to_dict()
        assert d["tasks_count"] == 2
        assert d["success"] is True

    def test_execution_to_dict(self):
        r = ExecutionResult(success=True, workflow_id="w", status="completed", total=3)
        assert r.to_dict()["total"] == 3

    def test_sync_to_dict(self):
        r = SyncResult(success=True, committed=True, commit_hash="abc")
        assert r.to_dict()["commit_hash"] == "abc"