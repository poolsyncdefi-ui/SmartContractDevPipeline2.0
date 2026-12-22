"""Tests P6 : endpoints /api/workflows, /api/security, /api/artifacts."""

from fastapi.testclient import TestClient

from src.api.web_dashboard import app


def _client():
    return TestClient(app, raise_server_exceptions=False)


class TestWorkflowsEndpoints:
    """Endpoints de workflow : consultation et erreurs."""

    def test_liste_vide(self):
        with _client() as client:
            r = client.get("/api/workflows/")
            assert r.status_code == 200
            body = r.json()
            assert "items" in body and "total" in body

    def test_workflow_inconnu_404(self):
        with _client() as client:
            assert client.get("/api/workflows/wf_inexistant").status_code == 404

    def test_execute_projet_inconnu_404(self):
        with _client() as client:
            r = client.post("/api/workflows/execute", json={"project_id": "nope"})
            assert r.status_code == 404

    def test_execute_sans_project_id_422(self):
        with _client() as client:
            r = client.post("/api/workflows/execute", json={})
            assert r.status_code == 422

    def test_plan_projet_inconnu_404(self):
        with _client() as client:
            r = client.post("/api/workflows/plan?project_id=nope")
            assert r.status_code == 404


class TestSecurityEndpoints:

    def test_reports_accessible(self):
        with _client() as client:
            r = client.get("/api/security/reports")
            assert r.status_code == 200
            assert isinstance(r.json(), list)

    def test_audit_code_minimal(self):
        with _client() as client:
            r = client.post("/api/security/audit", json={
                "code": "// SPDX-License-Identifier: MIT\npragma solidity ^0.8.24;\ncontract T {}\n",
                "contract_name": "T",
                "level": "level_1",
            })
            assert r.status_code == 200
            body = r.json()
            assert "score" in body
            assert "vulnerabilities" in body
            for key in ("critical_count", "high_count", "medium_count", "low_count"):
                assert key in body
            assert 0 <= body["score"] <= 100

    def test_niveau_invalide_422(self):
        with _client() as client:
            r = client.post("/api/security/audit", json={"code": "x", "level": "invalide"})
            assert r.status_code == 422


class TestArtifactsEndpoints:

    def test_liste_artefacts(self):
        with _client() as client:
            r = client.get("/api/artifacts/")
            assert r.status_code == 200
            body = r.json()
            assert "items" in body and "total" in body

    def test_artefact_inconnu_404(self):
        with _client() as client:
            assert client.get("/api/artifacts/inexistant").status_code == 404


class TestOpenAPI:

    def test_endpoints_documentes(self):
        with _client() as client:
            r = client.get("/api/openapi.json")
            assert r.status_code == 200
            paths = r.json()["paths"]
            for path in (
                "/api/workflows/execute",
                "/api/workflows/plan",
                "/api/workflows/{workflow_id}",
                "/api/security/audit",
                "/api/security/reports",
                "/api/artifacts/{artifact_id}",
            ):
                assert path in paths, path


class TestMiddlewareStartup:
    """Non-regression : les middlewares doivent etre compatibles ASGI."""

    def test_app_demarre(self):
        with _client() as client:
            r = client.get("/api/health")
            assert r.status_code == 200

    def test_middleware_heritent_de_base_http(self):
        from starlette.middleware.base import BaseHTTPMiddleware

        from src.api.web_dashboard import RateLimitMiddleware, RequestLoggingMiddleware

        assert issubclass(RequestLoggingMiddleware, BaseHTTPMiddleware)
        assert issubclass(RateLimitMiddleware, BaseHTTPMiddleware)


class TestHttpExceptionPropagation:
    """Non-regression : get_async_db ne doit pas transformer un 404 en 500."""

    def test_http_404_preserve(self):
        with _client() as client:
            r = client.get("/api/workflows/inexistant")
            assert r.status_code == 404

    def test_http_422_preserve(self):
        with _client() as client:
            r = client.post("/api/workflows/execute", json={})
            assert r.status_code == 422