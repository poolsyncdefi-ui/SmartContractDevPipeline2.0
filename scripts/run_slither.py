#!/usr/bin/env python3
# scripts/run_slither.py
# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Slither Execution Script
# ==============================================================================
"""
Script d'exécution de Slither pour la CI/CD.

Rôle Fonctionnel :
    Lance l'analyse statique Slither sur le projet de smart contracts,
    parse le rapport JSON, filtre les vulnérabilités selon leur sévérité
    et retourne un code de sortie non-nul si le seuil de blocage est
    dépassé.

Usage :
    python scripts/run_slither.py
    python scripts/run_slither.py --severity high
    python scripts/run_slither.py --target contracts/
    python scripts/run_slither.py --output reports/slither.json
    python scripts/run_slither.py --no-fail-on-findings

Codes de sortie :
    0 : Succès (aucune vulnérabilité au-dessus du seuil)
    1 : Vulnérabilités bloquantes détectées
    2 : Erreur d'exécution (Slither absent, timeout, etc.)
    3 : Configuration invalide (fichier manquant, chemin inexistant)

Environnement :
    CI     : GitHub Actions (ubuntu-latest)
    Local  : Windows / Linux / macOS
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ==============================================================================
# LOGGER
# ==============================================================================
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
logging.basicConfig(
    level=logging.INFO,
    format=LOG_FORMAT,
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("run_slither")


# ==============================================================================
# CONSTANTES
# ==============================================================================
DEFAULT_TARGET = "."
DEFAULT_CONFIG = "slither.config.json"
DEFAULT_OUTPUT = "slither-report.json"
DEFAULT_TIMEOUT = 300
DEFAULT_SEVERITY = "high"

# Hiérarchie des sévérités Slither
SEVERITY_ORDER = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
    "informational": 0,
}

# Sévérités qui font échouer la CI par défaut
DEFAULT_FAIL_ON = {"critical", "high"}


# ==============================================================================
# DÉTECTION DU BINAIRE SLITHER
# ==============================================================================
def find_slither() -> Optional[str]:
    """
    Localise l'exécutable Slither.

    Priorité :
        1. PATH système
        2. .venv/ (Linux/macOS puis Windows)
        3. venv/ (Linux/macOS puis Windows)
        4. Fallback None (le script utilisera `python -m slither`)

    Returns:
        Optional[str]: Chemin absolu vers le binaire, ou None.
    """
    # 1. PATH système
    slither_path = shutil.which("slither")
    if slither_path:
        return slither_path

    # 2. Venv local
    project_root = Path(__file__).resolve().parent.parent
    candidates = [
        project_root / ".venv" / "bin" / "slither",           # Linux/macOS
        project_root / ".venv" / "Scripts" / "slither.exe",   # Windows
        project_root / "venv" / "bin" / "slither",            # Linux/macOS
        project_root / "venv" / "Scripts" / "slither.exe",    # Windows
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    return None


# ==============================================================================
# PARSING DU RAPPORT
# ==============================================================================
def parse_slither_report(
    report_path: Path,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """
    Parse le rapport JSON généré par Slither.

    Args:
        report_path: Chemin vers le fichier `slither-report.json`.

    Returns:
        Tuple[List[Dict[str, Any]], Optional[str]]:
            - Liste des findings (détecteurs déclenchés)
            - Message d'erreur (None si succès)
    """
    if not report_path.exists():
        return [], f"Report file not found: {report_path}"

    try:
        with open(report_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        return [], f"Invalid JSON report: {e}"
    except OSError as e:
        return [], f"Cannot read report: {e}"

    if not data.get("success", False):
        error = data.get("error") or "Slither reported failure"
        return [], error

    detectors = (data.get("results") or {}).get("detectors") or []
    return detectors, None


def count_by_severity(findings: List[Dict[str, Any]]) -> Dict[str, int]:
    """Compte les findings par impact."""
    counts: Dict[str, int] = {}
    for f in findings:
        impact = (f.get("impact") or "unknown").lower()
        counts[impact] = counts.get(impact, 0) + 1
    return counts


def has_blocking_findings(
    findings: List[Dict[str, Any]],
    fail_on: Optional[set] = None,
) -> bool:
    """Indique si des findings bloquants sont présents."""
    fail_on = fail_on or DEFAULT_FAIL_ON
    return any(
        (f.get("impact") or "").lower() in fail_on for f in findings
    )


# ==============================================================================
# EXÉCUTION
# ==============================================================================
def run_slither(
    target: str,
    config_path: str,
    output_path: str,
    timeout: int,
) -> int:
    """
    Exécute Slither via subprocess.

    Args:
        target: Cible Solidity (répertoire ou fichier).
        config_path: Chemin vers slither.config.json.
        output_path: Chemin du rapport JSON de sortie.
        timeout: Timeout en secondes.

    Returns:
        int: Code de retour du processus Slither.

    Raises:
        SystemExit(2): Si Slither est absent ou timeout.
    """
    slither_bin = find_slither()

    if slither_bin:
        cmd = [slither_bin, target]
    else:
        logger.warning(
            "Slither binary not found in PATH, falling back to `python -m slither`"
        )
        cmd = [sys.executable, "-m", "slither", target]

    cmd.extend(["--config-file", config_path])
    cmd.extend(["--json", output_path])

    logger.info("Executing: %s", " ".join(cmd))

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        logger.error("Slither is not installed or not in PATH.")
        logger.error("HINT: pip install slither-analyzer")
        raise SystemExit(2)
    except subprocess.TimeoutExpired:
        logger.error("Slither timed out after %ds.", timeout)
        raise SystemExit(2)

    if result.stdout:
        logger.debug("Slither STDOUT:\n%s", result.stdout.strip()[:2000])
    if result.stderr:
        logger.debug("Slither STDERR:\n%s", result.stderr.strip()[:2000])

    return result.returncode


# ==============================================================================
# ARGUMENTS CLI
# ==============================================================================
def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse les arguments de la ligne de commande."""
    parser = argparse.ArgumentParser(
        description=(
            "Run Slither static analysis for the Smart Contract Dev Pipeline"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/run_slither.py
  python scripts/run_slither.py --severity high
  python scripts/run_slither.py --target contracts/ --output reports/slither.json
  python scripts/run_slither.py --no-fail-on-findings
        """,
    )
    parser.add_argument(
        "--target",
        default=DEFAULT_TARGET,
        help=f"Répertoire Solidity cible (défaut: {DEFAULT_TARGET})",
    )
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG,
        help=f"Fichier de configuration Slither (défaut: {DEFAULT_CONFIG})",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help=f"Rapport JSON de sortie (défaut: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--severity",
        default=DEFAULT_SEVERITY,
        choices=list(SEVERITY_ORDER.keys()),
        help=f"Seuil de sévérité (défaut: {DEFAULT_SEVERITY})",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help=f"Timeout en secondes (défaut: {DEFAULT_TIMEOUT})",
    )
    parser.add_argument(
        "--no-fail-on-findings",
        action="store_true",
        help="Ne pas retourner un code non-nul en cas de findings bloquants",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Activer les logs de debug",
    )
    return parser.parse_args(argv)


# ==============================================================================
# AFFICHAGE DU RAPPORT
# ==============================================================================
def print_report(
    findings: List[Dict[str, Any]],
    duration: float,
    success: bool,
) -> None:
    """Affiche un résumé lisible dans les logs CI."""
    logger.info("=" * 70)
    logger.info("SLITHER ANALYSIS REPORT")
    logger.info("=" * 70)
    logger.info("Duration : %.2fs", duration)
    logger.info("Success  : %s", success)

    counts = count_by_severity(findings)
    logger.info(
        "Findings : %d total | critical=%d high=%d medium=%d low=%d",
        len(findings),
        counts.get("critical", 0),
        counts.get("high", 0),
        counts.get("medium", 0),
        counts.get("low", 0),
    )

    if findings:
        logger.info("-" * 70)
        logger.info("Top findings:")
        for i, f in enumerate(findings[:10], 1):
            impact = (f.get("impact") or "?").upper()
            confidence = (f.get("confidence") or "?").upper()
            check = f.get("check", "unknown")
            logger.info(
                "  [%d] [%s/%s] %s", i, impact, confidence, check
            )
            desc = (f.get("description") or "").split("\n")[0][:120]
            if desc:
                logger.info("      %s", desc)

        if len(findings) > 10:
            logger.info("  ... and %d more", len(findings) - 10)

    logger.info("=" * 70)


# ==============================================================================
# MAIN
# ==============================================================================
def main(argv: Optional[List[str]] = None) -> int:
    """
    Point d'entrée principal.

    Returns:
        int: Code de sortie (0, 1, 2 ou 3).
    """
    args = parse_args(argv)

    if args.verbose:
        logger.setLevel(logging.DEBUG)

    logger.info("Starting Slither analysis")
    logger.info("  Target   : %s", args.target)
    logger.info("  Config   : %s", args.config)
    logger.info("  Output   : %s", args.output)
    logger.info("  Severity : %s", args.severity)
    logger.info("  Timeout  : %ds", args.timeout)

    # ---------------------------------------------------------------- Validation
    if not Path(args.target).exists():
        logger.error("Target does not exist: %s", args.target)
        return 3

    if not Path(args.config).exists():
        logger.error(
            "Config file required but not found: %s", args.config
        )
        return 3

    if args.timeout <= 0:
        logger.error("Timeout must be positive, got %d", args.timeout)
        return 3

    # ---------------------------------------------------------------- Exécution
    start_time = datetime.now(timezone.utc)

    try:
        run_slither(
            target=args.target,
            config_path=args.config,
            output_path=args.output,
            timeout=args.timeout,
        )
    except SystemExit as e:
        return int(e.code) if e.code is not None else 2

    duration = (datetime.now(timezone.utc) - start_time).total_seconds()

    # ---------------------------------------------------------------- Parsing
    findings, error = parse_slither_report(Path(args.output))

    if error:
        logger.error("Failed to parse Slither report: %s", error)
        print_report(findings=[], duration=duration, success=False)
        return 2

    print_report(findings=findings, duration=duration, success=True)

    # ---------------------------------------------------------------- Décision CI
    if has_blocking_findings(findings):
        if args.no_fail_on_findings:
            logger.warning(
                "Blocking findings detected but --no-fail-on-findings is set. "
                "Returning exit code 0."
            )
            return 0

        logger.error(
            "Blocking findings detected at severity >= %s. Failing CI.",
            args.severity,
        )
        return 1

    logger.info("Slither analysis passed with no blocking findings.")
    return 0


# ==============================================================================
# POINT D'ENTRÉE
# ==============================================================================
if __name__ == "__main__":
    sys.exit(main())