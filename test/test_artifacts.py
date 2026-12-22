"""Tests P7b : persistance des artefacts (deduction de type + extraction)."""

import pytest

from src.api.services.pipeline_service import (
    _artifact_type_for_path,
    _iter_artifacts,
)


class TestArtifactTypeDeduction:
    """Le type doit respecter la contrainte SQL `chk_artifact_type`."""

    @pytest.mark.parametrize("path,expected", [
        ("contracts/Token.sol", "solidity"),
        ("src/Vault.sol", "solidity"),
        ("test/Token.t.sol", "test"),
        ("test/generated.t.sol", "test"),
        ("docs/README.md", "doc"),
        ("README.txt", "doc"),
        ("report.md", "report"),
        ("security_report.pdf", "report"),
        ("config.yaml", "config"),
        ("foundry.toml", "config"),
        ("out/build.bin", "bytecode"),
        ("weird/data.xyz", "other"),
    ])
    def test_deduction(self, path, expected):
        assert _artifact_type_for_path(path) == expected

    def test_types_toujours_valides(self):
        valid = {
            "solidity", "test", "doc", "abi", "bytecode",
            "config", "report", "other",
        }
        for path in (
            "a.sol", "test/x.t.sol", "readme.md", "r.md",
            "c.yaml", "x.bin", "foo", "abi/Token.json",
        ):
            assert _artifact_type_for_path(path) in valid


class TestArtifactExtraction:
    """`_iter_artifacts` doit comprendre les cles des agents reels."""

    def test_code_du_developer_agent(self):
        result = {
            "status": "success",
            "code": "contract A {}",
            "tests": "contract T {}",
            "documentation": "# Doc",
        }
        pairs = dict(_iter_artifacts(result))
        assert pairs["contracts/generated.sol"] == "contract A {}"
        assert pairs["test/generated.t.sol"] == "contract T {}"
        assert pairs["docs/generated.md"] == "# Doc"

    def test_artifacts_dict_prioritaire(self):
        result = {"artifacts": {"contracts/X.sol": "X"}}
        pairs = dict(_iter_artifacts(result))
        assert pairs["contracts/X.sol"] == "X"

    def test_resultat_vide(self):
        assert list(_iter_artifacts({})) == []
        assert list(_iter_artifacts(None)) == []

    def test_ignore_valeurs_non_texte(self):
        result = {"code": 123, "artifacts": {"a.sol": None}}
        assert list(_iter_artifacts(result)) == []


class TestArtifactEndpoints:
    """Endpoints /api/artifacts."""

    def test_liste_accessible(self):
        from fastapi.testclient import TestClient

        from src.api.web_dashboard import app

        with TestClient(app, raise_server_exceptions=False) as client:
            assert client.get("/api/artifacts/").status_code == 200

    def test_filtre_type(self):
        from fastapi.testclient import TestClient

        from src.api.web_dashboard import app

        with TestClient(app, raise_server_exceptions=False) as client:
            r = client.get("/api/artifacts/?artifact_type=solidity")
            assert r.status_code == 200

    def test_artefact_inconnu_404(self):
        from fastapi.testclient import TestClient

        from src.api.web_dashboard import app

        with TestClient(app, raise_server_exceptions=False) as client:
            assert client.get("/api/artifacts/inexistant").status_code == 404