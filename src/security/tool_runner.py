# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Security Tool Runner
# ==============================================================================
# Fichier: src/security/tool_runner.py
# Description: Execution asynchrone des outils d'analyse de securite reels
#              (Slither, Halmos) avec capture structuree des resultats.
#
# Ce module remplace les methodes `_simulate_*` du ShieldOrchestrator, qui
# renvoyaient des findings codes en dur. Il execute reellement les binaires
# et normalise leur sortie au format attendu par l'orchestrateur.
#
# Particularites :
#   - Les outils sont lances via `asyncio.create_subprocess_exec` : le
#     pipeline reste non bloquant pendant une analyse longue.
#   - Un outil absent n'est PAS une erreur fatale : le resultat porte
#     `available=False` et l'orchestrateur poursuit avec les autres couches.
#   - Les rapports JSON sont ecrits dans un repertoire temporaire.
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


#: Correspondance impact Slither -> severite interne
SLITHER_IMPACT_TO_SEVERITY: Dict[str, str] = {
    "critical": "critical",
    "high": "high",
    "medium": "medium",
    "low": "low",
    "informational": "info",
    "info": "info",
    "optimization": "info",
}

#: Correspondance statut Halmos -> severite interne (un echec = probleme)
HALMOS_STATUS_TO_SEVERITY: Dict[str, str] = {
    "failed": "high",
    "error": "high",
    "timeout": "medium",
}


@dataclass
class ToolResult:
    """Resultat normalise d'une execution d'outil de securite."""

    tool: str
    available: bool = True
    success: bool = False
    returncode: Optional[int] = None
    findings: List[Dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None
    duration: float = 0.0
    raw_output: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tool": self.tool,
            "available": self.available,
            "success": self.success,
            "returncode": self.returncode,
            "findings": self.findings,
            "findings_count": len(self.findings),
            "error": self.error,
            "duration": self.duration,
        }


class SecurityToolRunner:
    """
    Execute les outils d'analyse de securite et normalise leurs resultats.

    Example:
        >>> runner = SecurityToolRunner()
        >>> result = await runner.run_slither("contracts/Token.sol")
        >>> result.findings
        [{'title': 'reentrancy-eth', 'severity': 'high', ...}]
    """

    def __init__(
        self,
        slither_path: Optional[str] = None,
        halmos_path: Optional[str] = None,
        forge_path: Optional[str] = None,
        config_path: Optional[str] = None,
    ):
        """
        Initialise le lanceur d'outils.

        Args:
            slither_path: Chemin/commande Slither (auto-detecte si None).
            halmos_path: Chemin/commande Halmos (auto-detecte si None).
            forge_path: Chemin/commande Forge (auto-detecte si None).
            config_path: Configuration Slither (optionnel).
        """
        self.slither_path = slither_path
        self.halmos_path = halmos_path
        self.forge_path = forge_path
        self.config_path = config_path

    # -------------------------------------------------------------------------
    # DETECTION DES BINAIRES
    # -------------------------------------------------------------------------

    @staticmethod
    def _resolve_binary(explicit: Optional[str], candidates: List[str]) -> Optional[str]:
        """
        Resout le chemin d'un binaire.

        Cherche dans l'ordre :
          1. le chemin explicite fourni,
          2. le PATH systeme,
          3. le repertoire `Scripts`/`bin` de l'interpreteur courant
             (cas d'un venv : `slither.exe` y est installe mais le venv
             n'est pas toujours dans le PATH du sous-processus).

        Args:
            explicit: Chemin fourni par l'appelant (prioritaire).
            candidates: Noms a chercher.

        Returns:
            Optional[str]: Chemin absolu ou None si introuvable.
        """
        if explicit:
            found = shutil.which(explicit)
            if found:
                return found
            if Path(explicit).exists():
                return str(Path(explicit).resolve())

        for name in candidates:
            found = shutil.which(name)
            if found:
                return found

        # Recherche dans le dossier de l'interpreteur (venv)
        exe_dir = Path(sys.executable).parent
        for name in candidates:
            for suffix in ("", ".exe", ".cmd", ".bat"):
                candidate = exe_dir / f"{name}{suffix}"
                if candidate.exists():
                    return str(candidate)

        return None

    def find_slither(self) -> Optional[str]:
        """Localise Slither (binaire ou module Python)."""
        return self._resolve_binary(self.slither_path, ["slither"])

    def find_halmos(self) -> Optional[str]:
        """Localise Halmos."""
        return self._resolve_binary(self.halmos_path, ["halmos"])

    def find_forge(self) -> Optional[str]:
        """Localise Forge (Foundry)."""
        return self._resolve_binary(self.forge_path, ["forge"])

    # -------------------------------------------------------------------------
    # EXECUTION GENERIQUE
    # -------------------------------------------------------------------------

    async def _run_command(
        self,
        cmd: List[str],
        timeout: int,
        cwd: Optional[Path] = None,
    ) -> tuple[int, str, str]:
        """
        Execute une commande de facon asynchrone (sans bloquer la boucle).

        Le sous-processus tourne dans un thread dedie via `asyncio.to_thread`
        plutot que `create_subprocess_exec` : cette derniere utilise des pipes
        overlapped sous Windows, indisponibles dans certains environnements
        (sandbox, services). `subprocess.run` est portable et le thread
        preserve le caractere non bloquant.

        Args:
            cmd: Commande et arguments.
            timeout: Timeout en secondes.
            cwd: Repertoire de travail.

        Returns:
            tuple[int, str, str]: (code retour, stdout, stderr)

        Raises:
            TimeoutError: Si la commande depasse le timeout.
            FileNotFoundError: Si le binaire est introuvable.
        """
        import subprocess

        def _execute() -> tuple[int, str, str]:
            try:
                completed = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    cwd=str(cwd) if cwd else None,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                raise TimeoutError(
                    f"Command timed out after {timeout}s: {' '.join(cmd[:2])}"
                )
            return (
                completed.returncode or 0,
                completed.stdout or "",
                completed.stderr or "",
            )

        return await asyncio.to_thread(_execute)

    # -------------------------------------------------------------------------
    # SLITHER
    # -------------------------------------------------------------------------

    async def run_slither(
        self,
        target: Path,
        timeout: int = 60,
    ) -> ToolResult:
        """
        Execute Slither sur un contrat ou un repertoire.

        Args:
            target: Fichier Solidity ou repertoire du projet.
            timeout: Timeout en secondes.

        Returns:
            ToolResult: Findings normalises.
        """
        started = asyncio.get_event_loop().time()
        binary = self.find_slither()

        if binary is None:
            # Fallback : module Python
            if not self._python_module_available("slither"):
                return ToolResult(
                    tool="slither",
                    available=False,
                    error="Slither is not installed (pip install slither-analyzer)",
                )
            base_cmd = [sys.executable, "-m", "slither"]
        else:
            base_cmd = [binary]

        with tempfile.TemporaryDirectory(prefix="slither_") as tmpdir:
            report = Path(tmpdir) / "slither-report.json"
            cmd = base_cmd + [str(target), "--json", str(report)]
            if self.config_path and Path(self.config_path).exists():
                cmd.extend(["--config-file", str(self.config_path)])

            try:
                code, stdout, stderr = await self._run_command(cmd, timeout)
            except TimeoutError as exc:
                return ToolResult(
                    tool="slither",
                    success=False,
                    error=str(exc),
                    duration=asyncio.get_event_loop().time() - started,
                )
            except FileNotFoundError as exc:
                return ToolResult(tool="slither", available=False, error=str(exc))

            findings = self._parse_slither_report(report, ignore_empty=True)
            duration = asyncio.get_event_loop().time() - started

            # Slither peut echouer avant l'analyse (ex. `~/.solc-select`
            # inaccessible, compilateur absent). On distingue ce cas d'une
            # analyse reussie sans finding : returncode != 0 et aucun rapport.
            failed_to_run = (
                code != 0 and not findings and report.exists() is False
            )

            return ToolResult(
                tool="slither",
                success=not failed_to_run,
                returncode=code,
                findings=findings,
                duration=duration,
                raw_output=(stdout or stderr)[:2000],
                error=(stderr[:500] or None) if failed_to_run else None,
            )

    @staticmethod
    def _parse_slither_report(
        report_path: Path,
        ignore_empty: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Convertit un rapport Slither en findings normalises.

        Args:
            report_path: Chemin du JSON Slither.
            ignore_empty: Ignorer l'absence de rapport (analyse vide).

        Returns:
            List[Dict[str, Any]]: Findings normalises.
        """
        if not report_path.exists():
            if ignore_empty:
                return []
            raise FileNotFoundError(report_path.name)

        try:
            data = json.loads(report_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Unreadable Slither report: %s", exc)
            return []

        detectors = (data.get("results") or {}).get("detectors") or []
        findings: List[Dict[str, Any]] = []

        for det in detectors:
            impact = str(det.get("impact") or "medium").lower()
            elements = det.get("elements") or []
            first = elements[0] if elements else {}
            source = first.get("source_mapping") or {}

            findings.append({
                "title": det.get("check") or det.get("detector") or "unknown",
                "description": det.get("description") or "",
                "severity": SLITHER_IMPACT_TO_SEVERITY.get(impact, "medium"),
                "impact": impact,
                "confidence": det.get("confidence"),
                "location": source.get("filename_short")
                or source.get("filename")
                or "",
                "line": (source.get("lines") or [None])[0],
                "tool": "slither",
            })

        return findings

    # -------------------------------------------------------------------------
    # HALMOS
    # -------------------------------------------------------------------------

    async def run_halmos(
        self,
        target: Path,
        contract: Optional[str] = None,
        function: Optional[str] = None,
        timeout: int = 300,
        depth: int = 10,
        loop: int = 2,
    ) -> ToolResult:
        """
        Execute Halmos (verification formelle) sur un projet Foundry.

        Args:
            target: Repertoire racine Foundry.
            contract: Contrat a verifier (optionnel).
            function: Fonction a verifier (optionnel).
            timeout: Timeout en secondes.
            depth: Profondeur d'execution symbolique.
            loop: Nombre d'iterations de boucle.

        Returns:
            ToolResult: Resultats normalises (un echec = finding).
        """
        started = asyncio.get_event_loop().time()
        binary = self.find_halmos()

        if binary is None:
            if not self._python_module_available("halmos"):
                return ToolResult(
                    tool="halmos",
                    available=False,
                    error="Halmos is not installed (pip install halmos)",
                )
            base_cmd = [sys.executable, "-m", "halmos"]
        else:
            base_cmd = [binary]

        with tempfile.TemporaryDirectory(prefix="halmos_") as tmpdir:
            report = Path(tmpdir) / "halmos.json"
            cmd = list(base_cmd)
            if contract:
                cmd.extend(["--contract", contract])
            if function:
                cmd.extend(["--function", function])
            cmd.extend(["--depth", str(depth), "--loop", str(loop)])
            cmd.extend(["--json-output", str(report)])

            try:
                code, stdout, stderr = await self._run_command(
                    cmd, timeout, cwd=target if target.is_dir() else target.parent
                )
            except TimeoutError as exc:
                return ToolResult(
                    tool="halmos",
                    success=False,
                    error=str(exc),
                    duration=asyncio.get_event_loop().time() - started,
                )
            except FileNotFoundError as exc:
                return ToolResult(tool="halmos", available=False, error=str(exc))

            findings = self._parse_halmos_report(report)
            duration = asyncio.get_event_loop().time() - started

            return ToolResult(
                tool="halmos",
                success=True,
                returncode=code,
                findings=findings,
                duration=duration,
                raw_output=(stdout or stderr)[:2000],
            )

    @staticmethod
    def _parse_halmos_report(report_path: Path) -> List[Dict[str, Any]]:
        """
        Convertit un rapport Halmos en findings normalises.

        Un test qui echoue (status failed/error/timeout) produit un finding.

        Args:
            report_path: Chemin du JSON Halmos.

        Returns:
            List[Dict[str, Any]]: Findings normalises.
        """
        if not report_path.exists():
            return []

        try:
            data = json.loads(report_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Unreadable Halmos report: %s", exc)
            return []

        tests = data if isinstance(data, list) else data.get("tests", [])
        findings: List[Dict[str, Any]] = []

        for test in tests or []:
            if not isinstance(test, dict):
                continue
            status = str(test.get("status", "")).lower()
            severity = HALMOS_STATUS_TO_SEVERITY.get(status)
            if severity is None:
                continue  # passed / skipped : pas un finding

            findings.append({
                "title": f"Property violation: {test.get('name') or 'unknown'}",
                "description": test.get("message")
                or f"Formal verification status: {status}",
                "severity": severity,
                "status": status,
                "counterexample": test.get("counterexample"),
                "location": test.get("contract") or "",
                "line": None,
                "tool": "halmos",
            })

        return findings

    # -------------------------------------------------------------------------
    # FORGE (tests unitaires + fuzzing)
    # -------------------------------------------------------------------------

    async def run_forge_test(
        self,
        target: Path,
        timeout: int = 300,
    ) -> ToolResult:
        """
        Execute `forge test` (tests unitaires et fuzzing).

        Args:
            target: Repertoire racine Foundry.
            timeout: Timeout en secondes.

        Returns:
            ToolResult: Echecs de tests convertis en findings.
        """
        started = asyncio.get_event_loop().time()
        binary = self.find_forge()

        if binary is None:
            return ToolResult(
                tool="forge",
                available=False,
                error="Forge is not installed (Foundry)",
            )

        try:
            code, stdout, stderr = await self._run_command(
                [binary, "test", "--json"], timeout, cwd=target if target.is_dir() else target.parent
            )
        except TimeoutError as exc:
            return ToolResult(
                tool="forge",
                success=False,
                error=str(exc),
                duration=asyncio.get_event_loop().time() - started,
            )

        findings = self._parse_forge_json(stdout)
        return ToolResult(
            tool="forge",
            success=(code == 0),
            returncode=code,
            findings=findings,
            duration=asyncio.get_event_loop().time() - started,
            raw_output=(stdout or stderr)[:2000],
        )

    @staticmethod
    def _parse_forge_json(stdout: str) -> List[Dict[str, Any]]:
        """Convertit la sortie JSON de `forge test` en findings."""
        findings: List[Dict[str, Any]] = []
        if not stdout.strip():
            return findings

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            return findings

        for suite_name, suite in (data or {}).items():
            if not isinstance(suite, dict):
                continue
            for test_name, result in (suite.get("test_results") or {}).items():
                if str(result.get("status", "")).lower() == "success":
                    continue
                findings.append({
                    "title": f"Test failed: {test_name}",
                    "description": (result.get("reason") or "Test did not pass"),
                    "severity": "high",
                    "tool": "forge",
                    "location": suite_name,
                    "line": None,
                })
        return findings

    # -------------------------------------------------------------------------
    # UTILITAIRES
    # -------------------------------------------------------------------------

    @staticmethod
    def _python_module_available(module: str) -> bool:
        """Indique si un module Python est importable."""
        import importlib.util

        try:
            return importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            return False


__all__ = ["SecurityToolRunner", "ToolResult"]