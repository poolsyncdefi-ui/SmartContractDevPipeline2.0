"""Tests P7 : diff side-by-side (logique pure) + endpoints diffs."""

import difflib

import pytest

from src.core.diff_service import (
    DiffRow,
    SideBySideDiff,
    build_side_by_side_diff,
    unified_diff_lines,
)

OLD = "line1\nline2\nline3"
NEW = "line1\nLINE2\nline3\nline4"


class TestSideBySideDiff:

    def test_fichiers_identiques(self):
        d = build_side_by_side_diff(OLD, OLD)
        assert d.added == 0 and d.removed == 0
        assert d.has_changes is False
        assert all(r.type == "equal" for r in d.rows)

    def test_ajout(self):
        d = build_side_by_side_diff("a", "a\nb")
        assert d.added == 1
        assert any(r.type == "added" and r.right == "b" for r in d.rows)

    def test_suppression(self):
        d = build_side_by_side_diff("a\nb", "a")
        assert d.removed == 1
        assert any(r.type == "removed" and r.left == "b" for r in d.rows)

    def test_modification(self):
        d = build_side_by_side_diff("old", "new")
        assert d.added == 1 and d.removed == 1
        assert any(r.type == "changed" for r in d.rows)

    def test_numeros_de_ligne(self):
        d = build_side_by_side_diff("a\nb", "a\nc")
        first = d.rows[0]
        assert first.left_number == 1 and first.right_number == 1
        changed = [r for r in d.rows if r.type == "changed"][0]
        assert changed.left_number == 2 and changed.right_number == 2

    def test_agregat_depuis_vide(self):
        d = build_side_by_side_diff("", "a\nb")
        assert d.added == 2 and d.removed == 0

    def test_to_dict_serialisable(self):
        d = build_side_by_side_diff(OLD, NEW)
        payload = d.to_dict()
        assert set(payload) == {"rows", "stats", "has_changes", "left_name", "right_name"}
        assert payload["stats"]["added"] == d.added
        assert isinstance(payload["rows"][0], dict)

    def test_lignes_alignees(self):
        d = build_side_by_side_diff(OLD, NEW)
        for row in d.rows:
            assert row.type in ("equal", "added", "removed", "changed")


class TestUnifiedDiff:

    def test_diff_unifie(self):
        lines = unified_diff_lines(OLD, NEW)
        assert any(l.startswith("---") for l in lines)
        assert any(l.startswith("+++") for l in lines)
        assert any(l.startswith("+") for l in lines)

    def test_identique_aucune_ligne(self):
        assert unified_diff_lines(OLD, OLD) == []


class TestDiffEndpoints:
    """Endpoints /api/diffs/{task_id}."""

    def test_diff_tache_inconnue_404(self):
        from fastapi.testclient import TestClient

        from src.api.web_dashboard import app

        with TestClient(app, raise_server_exceptions=False) as client:
            r = client.get("/api/diffs/tache_inexistante")
            assert r.status_code == 404

    def test_diff_unifie_tache_inconnue_404(self):
        from fastapi.testclient import TestClient

        from src.api.web_dashboard import app

        with TestClient(app, raise_server_exceptions=False) as client:
            r = client.get("/api/diffs/tache_inexistante/unified")
            assert r.status_code == 404

    def test_routes_documentees(self):
        from fastapi.testclient import TestClient

        from src.api.web_dashboard import app

        with TestClient(app, raise_server_exceptions=False) as client:
            paths = client.get("/api/openapi.json").json()["paths"]
            assert "/api/diffs/{task_id}" in paths
            assert "/api/diffs/{task_id}/unified" in paths