"""Tests de non-regression : verrouille les corrections de bugs bloquants.

Dossier de tests unique du projet : `test/` (singulier), partage avec les
tests Solidity de Foundry. pytest ne collecte que les `test_*.py`.
"""

import asyncio
import pathlib

import pytest


# =============================================================================
# a) NameError: Awaitable (intelligent_cache, adaptive_retry)
# =============================================================================

class TestAwaitableImports:
    """Les deux modules utilisaient Awaitable sans l'importer."""

    def test_intelligent_cache_imports_awaitable(self):
        import src.core.intelligent_cache as mod
        assert hasattr(mod, "Awaitable")

    def test_adaptive_retry_imports_awaitable(self):
        import src.core.adaptive_retry as mod
        assert hasattr(mod, "Awaitable")

    def test_cache_instantiable(self):
        from src.core.intelligent_cache import IntelligentCache, CacheStrategy
        cache = IntelligentCache(
            default_ttl=60, max_entries=10, strategy=CacheStrategy.ADAPTIVE
        )
        assert cache is not None

    def test_retry_instantiable(self):
        from src.core.adaptive_retry import AdaptiveRetry, RetryStrategy
        retry = AdaptiveRetry(strategy=RetryStrategy.EXPONENTIAL)
        assert retry is not None


# =============================================================================
# b) Symboles manquants
# =============================================================================

class TestMissingSymbols:
    """Symboles importes mais inexistants dans les modules cibles."""

    def test_circuit_breaker_open_error(self):
        from src.core.exceptions import CircuitBreakerOpenError
        err = CircuitBreakerOpenError("ouvert")
        assert err.code
        assert isinstance(err, Exception)

    def test_circuit_breaker_open_error_avec_details(self):
        from src.core.exceptions import CircuitBreakerOpenError
        err = CircuitBreakerOpenError(task_id="t1", retry_count=3, max_retries=3)
        assert "t1" in str(err)

    def test_shield_orchestrator_error(self):
        from src.core.exceptions import ShieldOrchestratorError
        assert ShieldOrchestratorError("x").code == "SHIELD_ORCHESTRATOR_ERROR"

    def test_analysis_error(self):
        from src.core.exceptions import AnalysisError
        assert AnalysisError("x").code == "ANALYSIS_ERROR"

    def test_verification_error(self):
        from src.core.exceptions import VerificationError
        assert VerificationError("x").code == "VERIFICATION_ERROR"

    def test_security_models(self):
        from src.core.models import SecurityFinding, SecurityReport, SecuritySeverity
        finding = SecurityFinding(
            id="f1", task_id="t1", severity="high", title="Reentrancy",
            description="desc", location="withdraw()", line=42,
        )
        assert finding.severity is SecuritySeverity.HIGH

        report = SecurityReport(
            task_id="t1", contract_path="C.sol",
            findings=[finding], security_score=75.0,
        )
        assert report.count_by_severity()["high"] == 1
        assert report.is_secure is False

    def test_security_shield_disponible(self):
        from src.security.shield_orchestrator import SecurityShield
        shield = SecurityShield()
        assert hasattr(shield, "run_full_audit")

    def test_get_current_version_disponible(self):
        from src.db.migrations import get_current_version
        assert callable(get_current_version)


# =============================================================================
# c) SkillConfig : alias Skill accepte les deux formes
# =============================================================================

class TestSkillAndModelAliases:
    """Les modeles a validation_alias='id' acceptaient uniquement `id=`."""

    def test_skill_par_skill_id(self):
        from src.core.models import Skill
        assert Skill(skill_id="s1", name="n", description="d").skill_id == "s1"

    def test_skill_par_id(self):
        from src.core.models import Skill
        assert Skill(id="s2", name="n", description="d").skill_id == "s2"

    def test_task_par_task_id(self):
        from src.core.models import Task
        task = Task(task_id="t1", name="n", agent_id="a", action="act")
        assert task.task_id == "t1"

    def test_task_par_id(self):
        from src.core.models import Task
        task = Task(id="t2", name="n", agent_id="a", action="act")
        assert task.task_id == "t2"

    def test_sprint_les_deux_formes(self):
        from src.core.models import Sprint
        assert Sprint(sprint_id="s1", name="n", project_id="p").sprint_id == "s1"
        assert Sprint(id="s2", name="n", project_id="p").sprint_id == "s2"


# =============================================================================
# d) StructuredLogger : API compatible `logging`
# =============================================================================

class TestStructuredLoggerCompat:
    """StructuredLogger n'exposait pas info/debug/warning/error/critical."""

    @pytest.mark.parametrize("method", ["info", "debug", "warning", "error", "critical"])
    def test_methodes_stdlib(self, method):
        from src.core.structured_logger import StructuredLogger, LogLevel
        logger = StructuredLogger("test_compat", log_level=LogLevel.CRITICAL)
        assert callable(getattr(logger, method))

    def test_appel_avec_contexte(self):
        from src.core.structured_logger import StructuredLogger, LogLevel
        logger = StructuredLogger("test_ctx", log_level=LogLevel.CRITICAL)
        # ne doit pas lever
        logger.info("message", event="test_event", task_id="t1")


# =============================================================================
# e) Demarrage des composants
# =============================================================================

class TestComponentsStartup:
    """Verifie que les points d'entree se chargent reellement."""

    def test_api_fastapi(self):
        from src.api.web_dashboard import app
        assert len(app.routes) > 0

    def test_cli_click(self):
        from src.cli.main import cli
        assert len(cli.commands) > 0

    def test_agents(self):
        from src.agents.factory.agent_factory import AgentFactory
        from src.agents.factory.skill_registry import SkillRegistry
        assert AgentFactory and SkillRegistry

    def test_orchestration(self):
        from src.orchestration.circuit_breaker import CircuitBreaker
        from src.orchestration.workflow_engine import WorkflowEngine
        assert CircuitBreaker and WorkflowEngine

    def test_securite(self):
        from src.security.formal_verifier import FormalVerifier
        from src.security.threat_simulator import ThreatSimulator
        assert FormalVerifier and ThreatSimulator


# =============================================================================
# f) Audit de securite de bout en bout
# =============================================================================

class TestSecurityAuditE2E:
    """L'adaptateur SecurityShield doit produire un resultat exploitable."""

    def test_audit_complet(self, tmp_path):
        from src.security.shield_orchestrator import SecurityShield, ShieldConfig

        contract = tmp_path / "Test.sol"
        contract.write_text(
            "// SPDX-License-Identifier: MIT\n"
            "pragma solidity ^0.8.24;\n"
            "contract Test {}\n",
            encoding="utf-8",
        )

        shield = SecurityShield(ShieldConfig(enable_fuzzing=False))
        result = asyncio.run(
            shield.run_full_audit(contract_path=contract, contract_name="Test")
        )

        assert set(result) >= {
            "secure", "score", "status", "vulnerabilities",
            "findings_count", "contract_name",
        }
        assert 0.0 <= result["score"] <= 100.0
        assert isinstance(result["vulnerabilities"], list)