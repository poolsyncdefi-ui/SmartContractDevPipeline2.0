# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Core Exceptions
# ==============================================================================
# Fichier: src/core/exceptions.py
# Description: Hiérarchie complète des exceptions personnalisées du pipeline.
#              Chaque exception stocke le contexte nécessaire au débogage.
#              Toutes les exceptions héritent de PipelineError.
# ==============================================================================

from typing import Optional, Any, Dict, List, Union
from datetime import datetime, timezone

# ==============================================================================
# EXCEPTION DE BASE
# ==============================================================================

class PipelineError(Exception):
    """
    Classe de base pour toutes les exceptions du pipeline.
    Toutes les exceptions personnalisées doivent en hériter.
    
    Attributes:
        message (str): Message d'erreur explicite
        details (Dict[str, Any]): Détails supplémentaires pour le débogage
        timestamp (str): Horodatage de l'erreur
        code (Optional[str]): Code d'erreur pour l'API
    """
    
    def __init__(
        self, 
        message: str, 
        details: Optional[Dict[str, Any]] = None,
        code: Optional[str] = None
    ):
        """
        Args:
            message: Message d'erreur explicite
            details: Dictionnaire de détails supplémentaires (optionnel)
            code: Code d'erreur pour l'API (optionnel)
        """
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.timestamp = datetime.now(timezone.utc).isoformat()
        self.code = code or self.__class__.__name__.upper()

    def __str__(self) -> str:
        """Retourne une représentation lisible de l'erreur."""
        base = f"[{self.timestamp}] {self.code}: {self.message}"
        if self.details:
            base += f"\n  Détails: {self.details}"
        return base
    
    def to_dict(self) -> Dict[str, Any]:
        """
        Convertit l'exception en dictionnaire pour l'API.
        
        Returns:
            Dict: Représentation de l'erreur
        """
        return {
            "code": self.code,
            "message": self.message,
            "details": self.details,
            "timestamp": self.timestamp,
            "type": self.__class__.__name__
        }


# ==============================================================================
# ERREURS DE CONFIGURATION
# ==============================================================================

class ConfigurationError(PipelineError):
    """
    Erreur de configuration.
    Levée lorsque :
    - Un fichier de configuration est manquant
    - Une variable d'environnement obligatoire est absente
    - Un fichier YAML est mal formé ou invalide
    """
    def __init__(
        self, 
        message: str, 
        config_file: Optional[str] = None, 
        missing_env: Optional[str] = None,
        field: Optional[str] = None,
        code: str = "CONFIG_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if config_file:
            d["config_file"] = config_file
        if missing_env:
            d["missing_env"] = missing_env
        if field:
            d["field"] = field
        super().__init__(message, d, code=code)


class EnvironmentVariableError(ConfigurationError):
    """
    Variable d'environnement manquante ou invalide.
    """
    def __init__(self, var_name: str, message: Optional[str] = None):
        if message is None:
            message = f"Environment variable '{var_name}' is missing or invalid"
        super().__init__(message, missing_env=var_name, code="ENV_ERROR")


class YAMLParseError(ConfigurationError):
    """
    Erreur de parsing d'un fichier YAML.
    """
    def __init__(self, file_path: str, line: Optional[int] = None, column: Optional[int] = None):
        details = {"file": file_path}
        if line:
            details["line"] = line
        if column:
            details["column"] = column
        message = f"Failed to parse YAML file: {file_path}"
        super().__init__(message, details=details, code="YAML_PARSE_ERROR")


# ==============================================================================
# ERREURS DE COMPÉTENCES (SKILLS)
# ==============================================================================

class SkillError(PipelineError):
    """
    Erreur lors de l'exécution d'une compétence.
    """
    def __init__(
        self, 
        skill_id: str, 
        message: str, 
        cause: Optional[Exception] = None, 
        code: str = "SKILL_ERROR",
        **kwargs
    ):
        """
        Args:
            skill_id: Identifiant de la compétence
            message: Message d'erreur
            cause: Exception originale (optionnel)
            code: Code d'erreur
            **kwargs: Détails supplémentaires
        """
        details = {"skill_id": skill_id}
        if cause:
            details["cause"] = str(cause)
            details["cause_type"] = type(cause).__name__
        details.update(kwargs)
        super().__init__(message, details, code=code)
        self.skill_id = skill_id
        self.cause = cause


class SkillNotFoundError(SkillError):
    """
    Compétence non trouvée dans le registre.
    """
    def __init__(self, skill_id: str, message: Optional[str] = None):
        if message is None:
            message = f"Skill '{skill_id}' not found in registry"
        super().__init__(skill_id, message, code="SKILL_NOT_FOUND")


class SkillValidationError(SkillError):
    """
    Erreur de validation des paramètres d'une compétence.
    """
    def __init__(
        self, 
        skill_id: str, 
        validation_errors: List[Dict[str, Any]], 
        message: Optional[str] = None
    ):
        if message is None:
            message = f"Validation failed for skill '{skill_id}'"
        super().__init__(
            skill_id, 
            message, 
            validation_errors=validation_errors,
            code="SKILL_VALIDATION_ERROR"
        )


class SkillExecutionTimeoutError(SkillError):
    """
    Timeout lors de l'exécution d'une compétence.
    """
    def __init__(
        self, 
        skill_id: str, 
        timeout_seconds: int, 
        message: Optional[str] = None
    ):
        if message is None:
            message = f"Skill '{skill_id}' timed out after {timeout_seconds}s"
        super().__init__(
            skill_id, 
            message, 
            timeout_seconds=timeout_seconds,
            code="SKILL_TIMEOUT"
        )


class SkillExecutionError(SkillError):
    """
    Erreur générale lors de l'exécution d'une compétence.
    """
    def __init__(
        self, 
        skill_id: str, 
        message: str, 
        cause: Optional[Exception] = None
    ):
        super().__init__(skill_id, message, cause=cause, code="SKILL_EXECUTION_ERROR")


class SkillDependencyError(SkillError):
    """
    Erreur de dépendance entre compétences.
    """
    def __init__(
        self, 
        skill_id: str, 
        missing_dependencies: List[str], 
        message: Optional[str] = None
    ):
        if message is None:
            message = f"Skill '{skill_id}' missing dependencies: {missing_dependencies}"
        super().__init__(
            skill_id, 
            message, 
            missing_dependencies=missing_dependencies,
            code="SKILL_DEPENDENCY_ERROR"
        )


# ==============================================================================
# ERREURS D'AGENTS
# ==============================================================================

class AgentError(PipelineError):
    """
    Erreur liée à un agent.
    """
    def __init__(
        self, 
        agent_id: str, 
        message: str, 
        cause: Optional[Exception] = None, 
        code: str = "AGENT_ERROR",
        **kwargs
    ):
        details = {"agent_id": agent_id}
        if cause:
            details["cause"] = str(cause)
            details["cause_type"] = type(cause).__name__
        details.update(kwargs)
        super().__init__(message, details, code=code)
        self.agent_id = agent_id
        self.cause = cause


class AgentNotFoundError(AgentError):
    """
    Agent non trouvé.
    """
    def __init__(self, agent_id: str, message: Optional[str] = None):
        if message is None:
            message = f"Agent '{agent_id}' not found"
        super().__init__(agent_id, message, code="AGENT_NOT_FOUND")


class AgentInitializationError(AgentError):
    """
    Erreur lors de l'initialisation d'un agent.
    """
    def __init__(self, agent_id: str, message: str, cause: Optional[Exception] = None):
        super().__init__(agent_id, f"Failed to initialize agent: {message}", cause=cause, code="AGENT_INIT_ERROR")


class AgentAlreadyRunningError(AgentError):
    """
    L'agent est déjà en cours d'exécution.
    """
    def __init__(self, agent_id: str, message: Optional[str] = None):
        if message is None:
            message = f"Agent '{agent_id}' is already running"
        super().__init__(agent_id, message, code="AGENT_ALREADY_RUNNING")


class AgentNotReadyError(AgentError):
    """
    L'agent n'est pas prêt pour l'exécution.
    """
    def __init__(self, agent_id: str, missing_skills: List[str], message: Optional[str] = None):
        if message is None:
            message = f"Agent '{agent_id}' is not ready: missing skills {missing_skills}"
        super().__init__(agent_id, message, missing_skills=missing_skills, code="AGENT_NOT_READY")


# ==============================================================================
# ERREURS DE TÂCHES
# ==============================================================================

class TaskError(PipelineError):
    """
    Erreur liée à l'exécution d'une tâche.
    """
    def __init__(
        self, 
        task_id: str, 
        message: str, 
        cause: Optional[Exception] = None,
        code: str = "TASK_ERROR",
        **kwargs
    ):
        details = {"task_id": task_id}
        if cause:
            details["cause"] = str(cause)
            details["cause_type"] = type(cause).__name__
        details.update(kwargs)
        super().__init__(message, details, code=code)
        self.task_id = task_id
        self.cause = cause


class TaskExecutionError(TaskError):
    """
    Erreur lors de l'exécution d'une tâche.
    """
    def __init__(self, task_id: str, message: str, cause: Optional[Exception] = None):
        super().__init__(task_id, message, cause=cause, code="TASK_EXECUTION_ERROR")


class TaskDependencyError(TaskError):
    """
    Erreur de dépendance entre tâches (DAG).
    """
    def __init__(
        self, 
        task_id: str, 
        missing_dependencies: List[str], 
        message: Optional[str] = None
    ):
        if message is None:
            message = f"Task '{task_id}' missing dependencies: {missing_dependencies}"
        super().__init__(
            task_id, 
            message, 
            missing_dependencies=missing_dependencies,
            code="TASK_DEPENDENCY_ERROR"
        )


class TaskCircularDependencyError(TaskError):
    """
    Cycle détecté dans le DAG des tâches.
    """
    def __init__(self, task_ids: List[str], message: Optional[str] = None):
        first_id = task_ids[0] if task_ids else "unknown"
        if message is None:
            message = f"Circular dependency detected: {' -> '.join(task_ids) if task_ids else 'unknown'}"
        super().__init__(
            first_id, 
            message, 
            cycle=task_ids,
            code="TASK_CIRCULAR_DEPENDENCY"
        )


class TaskTimeoutError(TaskError):
    """
    Timeout lors de l'exécution d'une tâche.
    """
    def __init__(self, task_id: str, timeout_seconds: int, message: Optional[str] = None):
        if message is None:
            message = f"Task '{task_id}' timed out after {timeout_seconds}s"
        super().__init__(task_id, message, timeout_seconds=timeout_seconds, code="TASK_TIMEOUT")


class TaskCancelledError(TaskError):
    """
    Tâche annulée.
    """
    def __init__(self, task_id: str, message: Optional[str] = None):
        if message is None:
            message = f"Task '{task_id}' was cancelled"
        super().__init__(task_id, message, code="TASK_CANCELLED")


# ==============================================================================
# ERREURS DE VALIDATION
# ==============================================================================

class ValidationError(PipelineError):
    """
    Erreur de validation (bonne pratique non respectée).
    """
    def __init__(self, rule_id: str, message: str, details: Optional[Dict[str, Any]] = None):
        full_details = {"rule_id": rule_id}
        if details:
            full_details.update(details)
        super().__init__(message, full_details, code="VALIDATION_ERROR")
        self.rule_id = rule_id


class MultipleValidationError(PipelineError):
    """
    Erreurs de validation multiples.
    """
    def __init__(self, errors: List[ValidationError], message: Optional[str] = None):
        if message is None:
            message = f"Validation failed with {len(errors)} errors"
        details = {"errors": [{"rule_id": e.rule_id, "message": e.message} for e in errors]}
        super().__init__(message, details, code="MULTIPLE_VALIDATION_ERROR")
        self.errors = errors


class BestPracticeViolationError(ValidationError):
    """
    Violation d'une bonne pratique.
    """
    def __init__(
        self, 
        rule_id: str, 
        message: str, 
        severity: str = "medium",
        suggestion: Optional[str] = None
    ):
        details = {"severity": severity}
        if suggestion:
            details["suggestion"] = suggestion
        super().__init__(rule_id, message, details)
        self.severity = severity
        self.suggestion = suggestion


# ==============================================================================
# ERREURS DE COMMUNICATION
# ==============================================================================

class CommunicationError(PipelineError):
    """
    Erreur de communication (bus, réseau, Redis, etc.).
    """
    def __init__(
        self, 
        message: str, 
        channel: Optional[str] = None, 
        cause: Optional[Exception] = None,
        code: str = "COMMUNICATION_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if channel: 
            d["channel"] = channel
        if cause: 
            d["cause"] = str(cause)
            d["cause_type"] = type(cause).__name__
        super().__init__(message, d, code=code)


class MessageBusError(CommunicationError):
    """
    Erreur spécifique au bus de messages.
    """
    def __init__(
        self, 
        message: str, 
        topic: Optional[str] = None, 
        operation: Optional[str] = None
    ):
        details = {}
        if topic:
            details["topic"] = topic
        if operation:
            details["operation"] = operation
        super().__init__(message, **details)
        self.code = "MESSAGE_BUS_ERROR"


class MessageSerializationError(CommunicationError):
    """
    Erreur de sérialisation/désérialisation des messages.
    """
    def __init__(self, message: str, message_type: Optional[str] = None):
        details = {}
        if message_type:
            details["message_type"] = message_type
        super().__init__(f"Message serialization error: {message}", **details)
        self.code = "MESSAGE_SERIALIZATION_ERROR"


class RedisConnectionError(CommunicationError):
    """
    Erreur de connexion à Redis.
    """
    def __init__(self, url: str, message: Optional[str] = None):
        if message is None:
            message = f"Failed to connect to Redis at {url}"
        super().__init__(message, channel="redis", details={"url": url})
        self.code = "REDIS_CONNECTION_ERROR"


# ==============================================================================
# ERREURS DE BASE DE CONNAISSANCES
# ==============================================================================

class KnowledgeBaseError(PipelineError):
    """
    Erreur d'accès à la base de connaissances (ChromaDB).
    """
    def __init__(
        self, 
        message: str, 
        collection: Optional[str] = None, 
        operation: Optional[str] = None,
        code: str = "KNOWLEDGE_BASE_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if collection: 
            d["collection"] = collection
        if operation: 
            d["operation"] = operation
        super().__init__(message, d, code=code)


class EmbeddingError(KnowledgeBaseError):
    """
    Erreur de génération d'embedding.
    """
    def __init__(self, message: str, text_preview: Optional[str] = None):
        details = {}
        if text_preview:
            details["text_preview"] = text_preview[:100] + "..." if len(text_preview) > 100 else text_preview
        super().__init__(f"Embedding generation failed: {message}", **details)
        self.code = "EMBEDDING_ERROR"


class ChromaDBConnectionError(KnowledgeBaseError):
    """
    Erreur de connexion à ChromaDB.
    """
    def __init__(self, host: str, port: int, message: Optional[str] = None):
        if message is None:
            message = f"Failed to connect to ChromaDB at {host}:{port}"
        super().__init__(message, collection="chromadb", details={"host": host, "port": port})
        self.code = "CHROMADB_CONNECTION_ERROR"


# ==============================================================================
# ERREURS GIT / GITHUB
# ==============================================================================

class GitSyncError(PipelineError):
    """
    Erreur lors des opérations Git/GitHub.
    """
    def __init__(
        self, 
        message: str, 
        repo: Optional[str] = None, 
        operation: Optional[str] = None,
        code: str = "GIT_SYNC_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if repo: 
            d["repo"] = repo
        if operation: 
            d["operation"] = operation
        super().__init__(message, d, code=code)


class GitAuthenticationError(GitSyncError):
    """
    Erreur d'authentification Git/GitHub.
    """
    def __init__(self, message: str = "GitHub authentication failed"):
        super().__init__(message, operation="authentication", code="GIT_AUTH_ERROR")


class GistPublishError(GitSyncError):
    """
    Erreur de publication de Gist.
    """
    def __init__(self, filename: str, message: str, status_code: Optional[int] = None):
        details = {"filename": filename}
        if status_code:
            details["status_code"] = status_code
        super().__init__(f"Failed to publish gist '{filename}': {message}", **details)
        self.code = "GIST_PUBLISH_ERROR"


class GitPushError(GitSyncError):
    """
    Erreur de push Git.
    """
    def __init__(self, branch: str, message: str, cause: Optional[Exception] = None):
        details = {"branch": branch}
        if cause:
            details["cause"] = str(cause)
        super().__init__(f"Failed to push to branch '{branch}': {message}", **details)
        self.code = "GIT_PUSH_ERROR"


# ==============================================================================
# ERREURS LLM
# ==============================================================================

class LLMError(PipelineError):
    """
    Erreur d'appel au LLM (Ollama/OpenAI).
    """
    def __init__(
        self, 
        message: str, 
        provider: Optional[str] = None, 
        model: Optional[str] = None,
        code: str = "LLM_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if provider: 
            d["provider"] = provider
        if model: 
            d["model"] = model
        super().__init__(message, d, code=code)


class LLMConnectionError(LLMError):
    """
    Erreur de connexion au serveur LLM.
    """
    def __init__(self, url: str, message: Optional[str] = None):
        if message is None:
            message = f"Failed to connect to LLM server at {url}"
        super().__init__(message, provider="ollama", details={"url": url})
        self.code = "LLM_CONNECTION_ERROR"


class LLMResponseError(LLMError):
    """
    Erreur de réponse du LLM (format invalide, timeout, etc.).
    """
    def __init__(self, message: str, response_preview: Optional[str] = None):
        details = {}
        if response_preview:
            details["response_preview"] = response_preview[:200] + "..." if len(response_preview) > 200 else response_preview
        super().__init__(message, **details)
        self.code = "LLM_RESPONSE_ERROR"


class LLMTimeoutError(LLMError):
    """
    Timeout lors de l'appel au LLM.
    """
    def __init__(self, timeout_seconds: int, message: Optional[str] = None):
        if message is None:
            message = f"LLM request timed out after {timeout_seconds}s"
        super().__init__(message, details={"timeout_seconds": timeout_seconds})
        self.code = "LLM_TIMEOUT_ERROR"


class LLMRateLimitError(LLMError):
    """
    Erreur de rate limit du LLM.
    """
    def __init__(self, retry_after: Optional[int] = None, message: Optional[str] = None):
        if message is None:
            message = "LLM rate limit exceeded"
        details = {}
        if retry_after:
            details["retry_after"] = retry_after
        super().__init__(message, **details)
        self.code = "LLM_RATE_LIMIT_ERROR"


# ==============================================================================
# ERREURS DE SÉCURITÉ
# ==============================================================================

class SecurityError(PipelineError):
    """
    Erreur liée à la sécurité (audit, analyse, etc.).
    """
    def __init__(
        self, 
        message: str, 
        tool: Optional[str] = None, 
        contract: Optional[str] = None,
        code: str = "SECURITY_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if tool: 
            d["tool"] = tool
        if contract: 
            d["contract"] = contract
        super().__init__(message, d, code=code)


class SecurityAuditError(SecurityError):
    """
    Erreur lors de l'audit de sécurité.
    """
    def __init__(self, tool: str, message: str, output: Optional[str] = None):
        details = {"output": output[:500] + "..." if output and len(output) > 500 else output}
        super().__init__(f"{tool} audit failed: {message}", tool=tool, **details)
        self.code = "SECURITY_AUDIT_ERROR"


class SecurityVulnerabilityFoundError(SecurityError):
    """
    Vulnérabilité de sécurité trouvée lors de l'audit.
    """
    def __init__(
        self, 
        vulnerabilities: List[Dict[str, Any]], 
        message: Optional[str] = None
    ):
        if message is None:
            message = f"Found {len(vulnerabilities)} security vulnerabilities"
        super().__init__(
            message, 
            details={"vulnerabilities": vulnerabilities},
            tool="security_audit"
        )
        self.code = "SECURITY_VULNERABILITY_FOUND"


class FormalVerificationError(SecurityError):
    """
    Erreur de vérification formelle.
    """
    def __init__(self, property_name: str, message: str, counterexample: Optional[str] = None):
        details = {"property": property_name}
        if counterexample:
            details["counterexample"] = counterexample
        super().__init__(f"Formal verification failed for '{property_name}': {message}", **details)
        self.code = "FORMAL_VERIFICATION_ERROR"


class ShieldOrchestratorError(SecurityError):
    """
    Erreur critique de l'orchestrateur de sécurité (Shield).

    Levée lorsque l'orchestration ne peut pas démarrer ou echoue de facon
    non recuperable (chemin de contrat invalide, etat interne incoherent).
    """
    def __init__(
        self,
        message: str,
        details: Optional[Dict[str, Any]] = None,
        code: str = "SHIELD_ORCHESTRATOR_ERROR",
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        super().__init__(message, code=code, details=d)


class AnalysisError(SecurityError):
    """
    Erreur lors d'une analyse de sécurité (statique, fuzzing, dépendances).
    """
    def __init__(
        self,
        message: str,
        details: Optional[Dict[str, Any]] = None,
        tool: Optional[str] = None,
        code: str = "ANALYSIS_ERROR",
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        super().__init__(message, tool=tool, code=code, details=d)


class VerificationError(SecurityError):
    """
    Erreur lors de la vérification formelle ou de la vérification de contrat.
    """
    def __init__(
        self,
        message: str,
        details: Optional[Dict[str, Any]] = None,
        code: str = "VERIFICATION_ERROR",
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        super().__init__(message, code=code, details=d)


# ==============================================================================
# ERREURS D'ORCHESTRATION
# ==============================================================================

class OrchestrationError(PipelineError):
    """
    Erreur lors de l'orchestration du workflow.
    """
    def __init__(
        self, 
        message: str, 
        workflow_id: Optional[str] = None, 
        step: Optional[int] = None,
        code: str = "ORCHESTRATION_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if workflow_id: 
            d["workflow_id"] = workflow_id
        if step is not None: 
            d["step"] = step
        super().__init__(message, d, code=code)


class CircuitBreakerError(OrchestrationError):
    """
    Erreur du circuit breaker (trop de tentatives).
    """
    def __init__(
        self, 
        task_id: str, 
        retry_count: int, 
        max_retries: int, 
        last_error: str
    ):
        details = {
            "retry_count": retry_count,
            "max_retries": max_retries,
            "last_error": last_error[:200] + "..." if len(last_error) > 200 else last_error
        }
        super().__init__(
            f"Circuit breaker open for task '{task_id}' after {retry_count} retries",
            workflow_id=task_id,
            **details
        )
        self.code = "CIRCUIT_BREAKER_ERROR"


class WorkflowBlockedError(OrchestrationError):
    """
    Workflow bloqué (aucune tâche prête à être exécutée).
    """
    def __init__(self, workflow_id: str, message: Optional[str] = None):
        if message is None:
            message = f"Workflow '{workflow_id}' is blocked: no tasks ready"
        super().__init__(message, workflow_id=workflow_id)
        self.code = "WORKFLOW_BLOCKED"


class CircuitBreakerOpenError(OrchestrationError):
    """
    Le circuit breaker est ouvert : l'appel est refuse sans etre execute.

    Exception levee lorsqu'un composant protege par un circuit breaker est
    en etat OPEN. Accepte soit un message simple, soit les parametres
    detailles (task_id, retry_count, max_retries) pour un diagnostic complet.
    """
    def __init__(
        self,
        message: Optional[str] = None,
        task_id: Optional[str] = None,
        retry_count: Optional[int] = None,
        max_retries: Optional[int] = None,
        details: Optional[Dict[str, Any]] = None,
        code: str = "CIRCUIT_BREAKER_OPEN",
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if retry_count is not None:
            d["retry_count"] = retry_count
        if max_retries is not None:
            d["max_retries"] = max_retries
        if message is None:
            if task_id and retry_count is not None and max_retries is not None:
                message = (
                    f"Circuit breaker open for task '{task_id}' "
                    f"after {retry_count}/{max_retries} retries"
                )
            elif task_id:
                message = f"Circuit breaker open for task '{task_id}'"
            else:
                message = "Circuit breaker is open"
        super().__init__(message, workflow_id=task_id, code=code, details=d)


class WorkflowTimeoutError(OrchestrationError):
    """
    Timeout du workflow.
    """
    def __init__(self, workflow_id: str, timeout_seconds: int, message: Optional[str] = None):
        if message is None:
            message = f"Workflow '{workflow_id}' timed out after {timeout_seconds}s"
        super().__init__(message, workflow_id=workflow_id, details={"timeout_seconds": timeout_seconds})
        self.code = "WORKFLOW_TIMEOUT"


# ==============================================================================
# ERREURS DE STOCKAGE
# ==============================================================================

class StorageError(PipelineError):
    """
    Erreur de stockage (base de données, fichiers, etc.).
    """
    def __init__(
        self, 
        message: str, 
        table: Optional[str] = None, 
        operation: Optional[str] = None,
        code: str = "STORAGE_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if table: 
            d["table"] = table
        if operation: 
            d["operation"] = operation
        super().__init__(message, d, code=code)


class DatabaseConnectionError(StorageError):
    """
    Erreur de connexion à la base de données.
    """
    def __init__(self, url: str, message: Optional[str] = None):
        if message is None:
            message = f"Failed to connect to database at {url}"
        super().__init__(message, operation="connection")
        self.code = "DB_CONNECTION_ERROR"


class DatabaseQueryError(StorageError):
    """
    Erreur lors de l'exécution d'une requête SQL.
    """
    def __init__(self, query: str, message: str, cause: Optional[Exception] = None):
        details = {"query": query[:200] + "..." if len(query) > 200 else query}
        if cause:
            details["cause"] = str(cause)
        super().__init__(f"Database query failed: {message}", **details)
        self.code = "DB_QUERY_ERROR"


class RecordNotFoundError(StorageError):
    """
    Enregistrement non trouvé dans la base de données.
    """
    def __init__(self, table: str, record_id: str, message: Optional[str] = None):
        if message is None:
            message = f"Record '{record_id}' not found in table '{table}'"
        super().__init__(message, table=table, details={"record_id": record_id})
        self.code = "RECORD_NOT_FOUND"


# ==============================================================================
# ERREURS D'ARTEFACTS
# ==============================================================================

class ArtifactError(PipelineError):
    """
    Erreur liée aux artefacts.
    """
    def __init__(
        self, 
        message: str, 
        artifact_id: Optional[str] = None, 
        artifact_type: Optional[str] = None,
        code: str = "ARTIFACT_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if artifact_id: 
            d["artifact_id"] = artifact_id
        if artifact_type: 
            d["artifact_type"] = artifact_type
        super().__init__(message, d, code=code)


class ArtifactNotFoundError(ArtifactError):
    """
    Artefact non trouvé.
    """
    def __init__(self, artifact_id: str, message: Optional[str] = None):
        if message is None:
            message = f"Artifact '{artifact_id}' not found"
        super().__init__(message, artifact_id=artifact_id)
        self.code = "ARTIFACT_NOT_FOUND"


class ArtifactStorageError(ArtifactError):
    """
    Erreur de stockage d'artefact.
    """
    def __init__(self, artifact_id: str, message: str, cause: Optional[Exception] = None):
        details = {}
        if cause:
            details["cause"] = str(cause)
        super().__init__(f"Failed to store artifact '{artifact_id}': {message}", artifact_id=artifact_id, **details)
        self.code = "ARTIFACT_STORAGE_ERROR"


# ==============================================================================
# ERREURS DE DÉPLOIEMENT
# ==============================================================================

class DeploymentError(PipelineError):
    """
    Erreur lors du déploiement.
    """
    def __init__(
        self, 
        message: str, 
        network: Optional[str] = None, 
        contract: Optional[str] = None,
        code: str = "DEPLOYMENT_ERROR",
        details: Optional[Dict[str, Any]] = None,
        **kwargs
    ):
        d = details or {}
        d.update(kwargs)
        if network: 
            d["network"] = network
        if contract: 
            d["contract"] = contract
        super().__init__(message, d, code=code)


class DeploymentTimeoutError(DeploymentError):
    """
    Timeout lors du déploiement.
    """
    def __init__(self, network: str, timeout_seconds: int, message: Optional[str] = None):
        if message is None:
            message = f"Deployment to '{network}' timed out after {timeout_seconds}s"
        super().__init__(message, network=network, details={"timeout_seconds": timeout_seconds})
        self.code = "DEPLOYMENT_TIMEOUT"


class ContractVerificationError(DeploymentError):
    """
    Erreur de vérification du contrat déployé.
    """
    def __init__(self, contract_address: str, message: str):
        super().__init__(f"Contract verification failed for {contract_address}: {message}", contract=contract_address)
        self.code = "CONTRACT_VERIFICATION_ERROR"


# ==============================================================================
# FONCTIONS UTILITAIRES
# ==============================================================================

def format_exception(e: Exception) -> Dict[str, Any]:
    """
    Formate une exception en dictionnaire pour les logs et l'API.
    
    Args:
        e: L'exception à formater
        
    Returns:
        Dictionnaire contenant le type, le message et les détails
    """
    result = {
        "type": type(e).__name__,
        "message": str(e),
    }
    
    if isinstance(e, PipelineError):
        result["code"] = e.code
        result["timestamp"] = e.timestamp
        result["details"] = e.details
    
    if isinstance(e, (SkillError, AgentError, TaskError)):
        if hasattr(e, "cause") and e.cause:
            result["cause"] = str(e.cause)
    
    return result


def exception_to_response(e: Exception) -> Dict[str, Any]:
    """
    Convertit une exception en réponse HTTP structurée.
    
    Args:
        e: L'exception à convertir
        
    Returns:
        Dictionnaire avec les champs 'error' et 'status_code'
    """
    formatted = format_exception(e)
    
    # Déterminer le statut HTTP
    status_code = 500
    if isinstance(e, (ValidationError, MultipleValidationError, BestPracticeViolationError)):
        status_code = 400
    elif isinstance(e, (ConfigurationError, EnvironmentVariableError)):
        status_code = 400
    elif isinstance(e, (SkillNotFoundError, AgentNotFoundError, ArtifactNotFoundError, RecordNotFoundError)):
        status_code = 404
    elif isinstance(e, (GitAuthenticationError, LLMConnectionError, DatabaseConnectionError, ChromaDBConnectionError)):
        status_code = 401
    elif isinstance(e, (CircuitBreakerError, WorkflowBlockedError)):
        status_code = 429
    elif isinstance(e, (LLMTimeoutError, TaskTimeoutError, SkillExecutionTimeoutError, WorkflowTimeoutError)):
        status_code = 408
    
    # Retourne une structure standardisée
    return {
        "error": formatted,
        "status_code": status_code
    }


def is_retryable(e: Exception) -> bool:
    """
    Vérifie si une exception est réessayable.
    
    Args:
        e: L'exception à vérifier
        
    Returns:
        bool: True si réessayable
    """
    retryable_types = (
        LLMConnectionError,
        LLMTimeoutError,
        LLMRateLimitError,
        RedisConnectionError,
        DatabaseConnectionError,
        ChromaDBConnectionError,
        CircuitBreakerError,
        GitAuthenticationError,
        CommunicationError
    )
    
    if isinstance(e, retryable_types):
        return True
    
    if isinstance(e, PipelineError) and e.code in [
        "LLM_CONNECTION_ERROR", "LLM_TIMEOUT_ERROR", "LLM_RATE_LIMIT_ERROR",
        "REDIS_CONNECTION_ERROR", "DB_CONNECTION_ERROR", "CHROMADB_CONNECTION_ERROR",
        "CIRCUIT_BREAKER_ERROR", "GIT_AUTH_ERROR", "COMMUNICATION_ERROR"
    ]:
        return True
    
    return False


def get_retry_delay(e: Exception, attempt: int) -> float:
    """
    Calcule le délai de retry en fonction de l'exception et du nombre de tentatives.
    
    Args:
        e: L'exception
        attempt: Numéro de la tentative (0-indexé)
        
    Returns:
        float: Délai en secondes
    """
    base_delay = 1.0
    
    if isinstance(e, LLMRateLimitError):
        # Si disponible, utiliser le retry_after du rate limit
        if hasattr(e, 'details') and e.details.get('retry_after'):
            return float(e.details['retry_after'])
    
    # Backoff exponentiel
    return base_delay * (2 ** attempt)


# ==============================================================================
# EXCEPTIONS COMPLEMENTAIRES (cycle de vie Web3, qualite, HITL)
# ==============================================================================
# Ces exceptions completent la hierarchie existante. Elles ne remplacent
# aucun nom : `PipelineError` reste l'exception racine du pipeline.

class ModelValidationError(ValidationError):
    """
    Echec de validation d'un modele (Pydantic ou type de parametre).
    """
    def __init__(self, message: str, model: Optional[str] = None, rule_id: str = "MODEL"):
        details = {"model": model} if model else None
        super().__init__(rule_id=rule_id, message=message, details=details)
        self.code = "MODEL_VALIDATION_ERROR"


class SchemaValidationError(ValidationError):
    """
    Echec de validation d'un schema (JSON Schema, signature, etc.).
    """
    def __init__(self, message: str, schema: Optional[str] = None, rule_id: str = "SCHEMA"):
        details = {"schema": schema} if schema else None
        super().__init__(rule_id=rule_id, message=message, details=details)
        self.code = "SCHEMA_VALIDATION_ERROR"


class AgentExecutionError(AgentError):
    """
    Echec lors de l'execution d'un agent.
    """
    def __init__(self, message: str, agent_id: str = "unknown", cause: Optional[Exception] = None):
        super().__init__(agent_id=agent_id, message=message, cause=cause,
                         code="AGENT_EXECUTION_ERROR")


class QualityGateError(PipelineError):
    """
    Non-respect d'un seuil de qualite (couverture, complexite, score).
    """
    def __init__(
        self,
        message: str,
        gate: Optional[str] = None,
        threshold: Optional[float] = None,
        actual: Optional[float] = None,
    ):
        details = {}
        if gate:
            details["gate"] = gate
        if threshold is not None:
            details["threshold"] = threshold
        if actual is not None:
            details["actual"] = actual
        super().__init__(message, details, code="QUALITY_GATE_ERROR")


class SecurityValidationError(SecurityError):
    """
    Detection de vulnerabilites critiques bloquantes (Slither/Mythril).
    """
    def __init__(self, message: str, vulnerabilities: Optional[List[Any]] = None):
        details = {"vulnerabilities": vulnerabilities or []}
        super().__init__(message, code="SECURITY_VALIDATION_ERROR", details=details)


class ContractCompilationError(PipelineError):
    """
    Echec de compilation d'un contrat Solidity.
    """
    def __init__(self, message: str, contract: Optional[str] = None, output: Optional[str] = None):
        details = {}
        if contract:
            details["contract"] = contract
        if output:
            details["output"] = output[:1000] + "..." if len(output) > 1000 else output
        super().__init__(message, details, code="CONTRACT_COMPILATION_ERROR")


class HumanValidationRequired(PipelineError):
    """
    Le pipeline est mis en pause et attend une decision humaine (HITL).

    Exception de controle de flux : elle n'indique pas une panne mais une
    attente volontaire de validation par un operateur.
    """
    def __init__(
        self,
        message: str = "Human validation required",
        task_id: Optional[str] = None,
        checkpoint: Optional[str] = None,
    ):
        details = {}
        if task_id:
            details["task_id"] = task_id
        if checkpoint:
            details["checkpoint"] = checkpoint
        super().__init__(message, details, code="HUMAN_VALIDATION_REQUIRED")


class ApprovalRejectedError(PipelineError):
    """
    Une validation humaine a ete refusee (rejet HITL).
    """
    def __init__(self, message: str = "Approval rejected", task_id: Optional[str] = None, reason: Optional[str] = None):
        details = {}
        if task_id:
            details["task_id"] = task_id
        if reason:
            details["reason"] = reason
        super().__init__(message, details, code="APPROVAL_REJECTED")


# ==============================================================================
# TEST UNITAIRE (si exécuté directement)
# ==============================================================================

if __name__ == "__main__":
    # Exemple de test rapide
    try:
        raise SkillNotFoundError("test_skill")
    except SkillNotFoundError as e:
        print(f"Exception attrapée: {e}")
        print(f"Formaté: {format_exception(e)}")
    
    try:
        raise CircuitBreakerError("task_123", 3, 3, "Too many failures")
    except CircuitBreakerError as e:
        print(f"Exception attrapée: {e}")
        print(f"Formaté: {format_exception(e)}")
        print(f"Réessayable: {is_retryable(e)}")
    
    try:
        raise LLMTimeoutError(30)
    except LLMTimeoutError as e:
        print(f"Exception attrapée: {e}")
        print(f"Réessayable: {is_retryable(e)}")
        print(f"Délai de retry: {get_retry_delay(e, 2)}s")
    
    try:
        raise MultipleValidationError([
            ValidationError("BP001", "Missing license"),
            ValidationError("BP002", "Missing pragma")
        ])
    except MultipleValidationError as e:
        response = exception_to_response(e)
        print(f"Réponse HTTP: {response}")