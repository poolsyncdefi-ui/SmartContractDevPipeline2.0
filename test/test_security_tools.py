"""Tests P2 : execution reelle des outils de securite (plus de simulation)."""

import asyncio
import json
import pathlib

import pytest

from src.security.tool_runner import SecurityToolRunner, ToolResult


# =============================================================================
# Detection des binaires
# =============================================================================

class TestBinaryDetection:

    def test_forge_detecte(self):
        runner = SecurityToolRunner()
        assert runner.find_forge() is not None

    def test_chemins_venv_detectes(self):
        """Les binaires installes dans venv/Scripts doivent etre trouves."""
        runner = SecurityToolRunner()
        # slither et halmos sont installes dans le venv du projet
        assert runner.find_slither() is not None
        assert runner.find_halmos() is not None

    def test_module_python_disponible(self):
        runner = SecurityToolRunner()
        assert runner._python_module_available("slither") is True
        assert runner._python_module_available("module_inexistant_xyz") is False


# =============================================================================
# Parsing des rapports (sans executer les outils)
# =============================================================================

class TestSlitherParsing:

    def test_parsing_rapport_valide(self, tmp_path):
        report = tmp_path / "slither.json"
        report.write_text(json.dumps({
            "success": True,
            "results": {
                "detectors": [
                    {
                        "check": "reentrancy-eth",
                        "impact": "High",
                        "confidence": "Medium",
                        "description": "Reentrancy in withdraw()",
                        "elements": [{
                            "source_mapping": {
                                "filename_short": "src/Vault.sol",
                                "lines": [12],
                            }
                        }],
                    }
                ]
            },
        }), encoding="utf-8")

        findings = SecurityToolRunner._parse_slither_report(report)

        assert len(findings) == 1
        f = findings[0]
        assert f["title"] == "reentrancy-eth"
        assert f["severity"] == "high"
        assert f["location"] == "src/Vault.sol"
        assert f["line"] == 12
        assert f["tool"] == "slither"

    def test_rapport_absent_retourne_vide(self, tmp_path):
        assert SecurityToolRunner._parse_slither_report(tmp_path / "absent.json") == []

    def test_rapport_invalide_retourne_vide(self, tmp_path):
        report = tmp_path / "bad.json"
        report.write_text("{ pas du json", encoding="utf-8")
        assert SecurityToolRunner._parse_slither_report(report) == []

    def test_mapping_severites(self):
        from src.security.tool_runner import SLITHER_IMPACT_TO_SEVERITY
        assert SLITHER_IMPACT_TO_SEVERITY["high"] == "high"
        assert SLITHER_IMPACT_TO_SEVERITY["informational"] == "info"
        assert SLITHER_IMPACT_TO_SEVERITY["optimization"] == "info"


class TestHalmosParsing:

    def test_echec_produit_un_finding(self, tmp_path):
        report = tmp_path / "halmos.json"
        report.write_text(json.dumps({
            "tests": [
                {"name": "check_invariant()", "status": "failed",
                 "message": "assertion failed"},
                {"name": "check_ok()", "status": "passed"},
            ]
        }), encoding="utf-8")

        findings = SecurityToolRunner._parse_halmos_report(report)

        assert len(findings) == 1
        assert "check_invariant" in findings[0]["title"]
        assert findings[0]["severity"] == "high"
        assert findings[0]["tool"] == "halmos"

    def test_tous_passes_aucun_finding(self, tmp_path):
        report = tmp_path / "halmos.json"
        report.write_text(json.dumps({
            "tests": [{"name": "ok", "status": "passed"}]
        }), encoding="utf-8")
        assert SecurityToolRunner._parse_halmos_report(report) == []


class TestForgeParsing:

    def test_echec_test_converti(self):
        stdout = json.dumps({
            "test/Counter.t.sol:CounterTest": {
                "test_results": {
                    "test_Increment()": {"status": "Success"},
                    "test_Bad()": {"status": "Failure", "reason": "assertion failed"},
                }
            }
        })
        findings = SecurityToolRunner._parse_forge_json(stdout)

        assert len(findings) == 1
        assert "test_Bad" in findings[0]["title"]
        assert findings[0]["tool"] == "forge"

    def test_sortie_non_json(self):
        assert SecurityToolRunner._parse_forge_json("pas du json") == []
        assert SecurityToolRunner._parse_forge_json("") == []


# =============================================================================
# ToolResult
# =============================================================================

class TestToolResult:

    def test_to_dict(self):
        r = ToolResult(tool="slither", success=True, findings=[{"a": 1}])
        d = r.to_dict()
        assert d["findings_count"] == 1
        assert d["tool"] == "slither"

    def test_outil_indisponible(self):
        r = ToolResult(tool="slither", available=False, error="not installed")
        assert r.to_dict()["available"] is False


# =============================================================================
# Orchestrateur : plus de simulation
# =============================================================================

class TestNoMoreSimulation:

    def test_aucune_methode_simulate(self):
        import src.security.shield_orchestrator as mod
        import inspect

        source = inspect.getsource(mod)
        assert "_simulate_slither" not in source
        assert "_simulate_halmos" not in source
        assert "_simulate_fuzzing" not in source
        assert "Reentrancy vulnerability" not in source or "simul" not in source.lower()

    def test_orchestrateur_utilise_le_runner(self):
        from src.security.shield_orchestrator import ShieldConfig, ShieldOrchestrator

        orch = ShieldOrchestrator(ShieldConfig(enable_fuzzing=False))
        assert isinstance(orch._runner, SecurityToolRunner)
        assert hasattr(orch, "tool_results")

    def test_exposition_des_resultats_bruts(self):
        from src.security.shield_orchestrator import ShieldConfig, ShieldOrchestrator

        orch = ShieldOrchestrator(ShieldConfig(enable_fuzzing=False))
        assert isinstance(orch.tool_results, dict)


# =============================================================================
# Encodage des rapports (non-regression cp1252 Windows)
# =============================================================================

class TestReportEncoding:

    def test_rapport_markdown_utf8(self, tmp_path):
        """Le rapport contient des emojis : l'ecriture doit forcer utf-8."""
        from src.security.shield_orchestrator import ShieldConfig, ShieldOrchestrator

        orch = ShieldOrchestrator(ShieldConfig(
            output_dir=str(tmp_path),
            generate_json_report=False,
            generate_markdown_report=False,
        ))

        class FakeReport:
            contract_name = "Test"
            task_id = "t1"
            contract_path = "T.sol"
            security_score = 90
            generated_at = __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            )
            findings = []

        target = tmp_path / "r.md"
        asyncio.run(orch._save_markdown_report(FakeReport(), target))

        assert target.exists()
        assert "✅" in target.read_text(encoding="utf-8")