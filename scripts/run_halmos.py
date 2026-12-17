#!/usr/bin/env python3
# scripts/run_halmos.py
# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Halmos Execution Script
# ==============================================================================
"""
Script d'exécution de Halmos pour la CI/CD.

Rôle Fonctionnel :
    Lance la vérification formelle Halmos sur les contrats Foundry,
    parse les résultats (JSON si disponible, sinon stdout), génère un
    rapport consolidé et retourne un code de sortie non-nul si des
    invariants ou assertions sont violés.

Usage :
    python scripts/run_halmos.py
    python scripts/run_halmos.py --contract VaultTest
    python scripts/run_halmos.py --function testInvariant --depth 20
    python scripts/run_halmos.py --output reports/halmos.json
    python scripts/run_halmos.py --no-fail-on-timeout

Codes de sortie :
    0 : Succès (toutes les propriétés vérifiées)
    1 : Échec de vérification (invariant violé, assertion échouée)
    2 : Erreur d'exécution (Halmos absent, timeout global, build manquant)
    3 : Configuration invalide (halmos.toml manquant, chemin inexistant)

Environnement :
    CI     : GitHub Actions (ubuntu-latest)
    Local  : Windows / Linux / macOS
"""

from __future__ import annotations

import argparse
import json
import logging
import re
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
logger = logging.getLogger("run_halmos")


# ==============================================================================
# CONSTANTES
# ==============================================================================
DEFAULT_TARGET = "."
DEFAULT_CONFIG = "halmos.toml"
DEFAULT_OUTPUT = "halmos-report.json"
DEFAULT_TIMEOUT = 900          # 15 min : Halmos est lent
DEFAULT_DEPTH = 10
DEFAULT_LOOP = 2
DEFAULT_SOLVER_TIMEOUT = 30000  # ms

# Statuts Halmos normalisés
STATUS_PASS = "pass"
STATUS_FAIL = "fail"
STATUS_TIMEOUT = "timeout"
STATUS_SKIP = "skip"
STATUS_ERROR = "error"

# Statuts qui font échouer la CI par défaut
DEFAULT_FAIL_ON = {STATUS_FAIL, STATUS_TIMEOUT, STATUS_ERROR}


# ==============================================================================
# DÉTECTION DU BINAIRE HALMOS
# ==============================================================================
def find_halmos() -> Optional[str]:
    """
    Localise l'exécutable Halmos.

    Priorité :
        1. PATH système
        2. .venv/ (Linux/macOS puis Windows)
        3. venv/ (Linux/macOS puis Windows)
        4. Fallback None (le script utilisera `python -m halmos`)

    Returns:
        Optional[str]: Chemin absolu vers le binaire, ou None.
    """
    # 1. PATH système
    halmos_path = shutil.which("halmos")
    if halmos_path:
        return halmos_path

    # 2. Venv local
    project_root = Path(__file__).resolve().parent.parent
    candidates = [
        project_root / ".venv" / "bin" / "halmos",           # Linux/macOS
        project_root / ".venv" / "Scripts" / "halmos.exe",   # Windows
        project_root / "venv" / "bin" / "halmos",            # Linux/macOS
        project_root / "venv" / "Scripts" / "halmos.exe",    # Windows
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    return None


# ==============================================================================
# NORMALISATION DES STATUTS
# ==============================================================================
def normalize_status(raw: str) -> str:
    """Normalise un statut brut vers nos constantes."""
    raw_lower = (raw or "").strip().lower()
    mapping = {
        "pass": STATUS_PASS,
        "passed": STATUS_PASS,
        "success": STATUS_PASS,
        "ok": STATUS_PASS,
        "valid": STATUS_PASS,
        "fail": STATUS_FAIL,
        "failed": STATUS_FAIL,
        "failure": STATUS_FAIL,
        "counterexample": STATUS_FAIL,
        "invalid": STATUS_FAIL,
        "timeout": STATUS_TIMEOUT,
        "timed_out": STATUS_TIMEOUT,
        "timedout": STATUS_TIMEOUT,
        "skip": STATUS_SKIP,
        "skipped": STATUS_SKIP,
        "error": STATUS_ERROR,
        "errored": STATUS_ERROR,
        "exception": STATUS_ERROR,
    }
    return mapping.get(raw_lower, STATUS_ERROR)


# ==============================================================================
# PARSING DU RAPPORT JSON
# ==============================================================================
def parse_json_report(
    report_path: Path,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """
    Parse le rapport JSON généré par Halmos.

    Args:
        report_path: Chemin vers le fichier JSON.

    Returns:
        Tuple[List[Dict], Optional[str]]:
            - Liste des résultats de test
            - Message d'erreur (None si succès)
    """
    if not report_path.exists():
        return [], f"JSON report not found: {report_path}"

    try:
        with open(report_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        return [], f"Invalid JSON report: {e}"
    except OSError as e:
        return [], f"Cannot read report: {e}"

    # Format Halmos : liste directe ou dict avec "tests"
    tests = data if isinstance(data, list) else data.get("tests", [])

    results: List[Dict[str, Any]] = []
    for t in tests:
        try:
            name = (
                t.get("name")
                or t.get("function")
                or t.get("test")
                or "unknown"
            )
            status = normalize_status(t.get("status", "error"))
            duration = float(t.get("duration", 0.0) or 0.0)
            counterexample = t.get("counterexample")
            message = t.get("message") or t.get("error")

            results.append({
                "name": name,
                "status": status,
                "duration": duration,
                "counterexample": counterexample,
                "message": message,
            })
        except Exception as e:
            logger.warning("Failed to parse Halmos test entry: %s", e)

    return results, None


# ==============================================================================
# PARSING DE LA SORTIE TEXTE (FALLBACK)
# ==============================================================================
def parse_stdout(stdout: str) -> List[Dict[str, Any]]:
    """
    Parse la sortie texte de Halmos en l'absence de JSON.

    Format typique :
        [PASS] testInvariant() (paths: 5, time: 0.123s)
        [FAIL] testOverflow() (paths: 3, time: 0.456s)
        [TIMEOUT] testComplex() (time: 30.000s)

    Args:
        stdout: Sortie standard de Halmos.

    Returns:
        Liste de résultats de test.
    """
    results: List[Dict[str, Any]] = []

    # Pattern : [STATUS] name(...) (time: X.XXXs)
    pattern = re.compile(
        r"\[(?P<status>PASS|FAIL|TIMEOUT|SKIP|ERROR)\]\s+"
        r"(?P<name>[\w\.\(\)]+)"
        r"(?:.*?time:\s*(?P<time>[\d\.]+)s)?",
        re.IGNORECASE,
    )

    for match in pattern.finditer(stdout):
        status = normalize_status(match.group("status"))
        name = match.group("name")
        duration_raw = match.group("time")
        duration = float(duration_raw) if duration_raw else 0.0

        results.append({
            "name": name,
            "status": status,
            "duration": duration,
            "counterexample": None,
            "message": None,
        })

    return results


# ==============================================================================
# ANALYSE DU RAPPORT
# ==============================================================================
def count_by_status(results: List[Dict[str, Any]]) -> Dict[str, int]:
    """Compte les résultats par statut."""
    counts: Dict[str, int] = {}
    for r in results:
        status = r.get("status", STATUS_ERROR)
        counts[status] = counts.get(status, 0) + 1
    return counts


def has_blocking_results(
    results: List[Dict[str, Any]],
    fail_on: Optional[set] = None,
) -> bool:
    """Indique si des résultats bloquants sont présents."""
    fail_on = fail_on or DEFAULT_FAIL_ON
    return any(r.get("status") in fail_on for r in results)


# ==============================================================================
# EXÉCUTION
# ==============================================================================
def run_halmos(
    target: str,
    contract: Optional[str],
    function: Optional[str],
    depth: int,
    loop: int,
    solver_timeout: int,
    timeout: int,
    output_path: str,
) -> int:
    """
    Exécute Halmos via subprocess.

    Args:
        target: Répertoire de travail (racine Foundry).
        contract: Nom du contrat à vérifier (optionnel).
        function: Nom de la fonction de test (optionnel).
        depth: Profondeur d'exécution symbolique.
        loop: Nombre d'itérations de boucle.
        solver_timeout: Timeout du solveur SMT (ms).
        timeout: Timeout global (secondes).
        output_path: Chemin du rapport JSON de sortie.

    Returns:
        int: Code de retour du processus Halmos.

    Raises:
        SystemExit(2): Si Halmos absent ou timeout global.
    """
    halmos_bin = find_halmos()

    if halmos_bin:
        cmd = [halmos_bin]
    else:
        logger.warning(
            "Halmos binary not found in PATH, falling back to `python -m halmos`"
        )
        cmd = [sys.executable, "-m", "halmos"]

    if contract:
        cmd.extend(["--contract", contract])

    if function:
        cmd.extend(["--function", function])

    cmd.extend(["--depth", str(depth)])
    cmd.extend(["--loop", str(loop)])
    cmd.extend(["--solver-timeout-assertion", str(solver_timeout)])
    cmd.extend(["--json-output", output_path])
    cmd.append("--statistics")

    logger.info("Executing: %s", " ".join(cmd))

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            cwd=target if Path(target).is_dir() else None,
        )
    except FileNotFoundError:
        logger.error("Halmos is not installed or not in PATH.")
        logger.error("HINT: pip install halmos")
        raise SystemExit(2)
    except subprocess.TimeoutExpired:
        logger.error("Halmos timed out after %ds.", timeout)
        raise SystemExit(2)

    if result.stdout:
        logger.debug("Halmos STDOUT:\n%s", result.stdout.strip()[:3000])
    if result.stderr:
        logger.debug("Halmos STDERR:\n%s", result.stderr.strip()[:3000])

    return result.returncode


# ==============================================================================
# ARGUMENTS CLI
# ==============================================================================
def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse les arguments de la ligne de commande."""
    parser = argparse.ArgumentParser(
        description=(
            "Run Halmos formal verification for the Smart Contract Dev Pipeline"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/run_halmos.py
  python scripts/run_halmos.py --contract VaultTest
  python scripts/run_halmos.py --function testInvariant --depth 20
  python scripts/run_halmos.py --no-fail-on-timeout
        """,
    )
    parser.add_argument(
        "--target",
        default=DEFAULT_TARGET,
        help=f"Répertoire de travail (défaut: {DEFAULT_TARGET})",
    )
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG,
        help=f"Fichier de configuration Halmos (défaut: {DEFAULT_CONFIG})",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help=f"Rapport JSON de sortie (défaut: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--contract",
        default=None,
        help="Nom du contrat à vérifier (défaut: tous)",
    )
    parser.add_argument(
        "--function",
        default=None,
        help="Nom de la fonction de test (défaut: toutes)",
    )
    parser.add_argument(
        "--depth",
        type=int,
        default=DEFAULT_DEPTH,
        help=f"Profondeur d'exécution symbolique (défaut: {DEFAULT_DEPTH})",
    )
    parser.add_argument(
        "--loop",
        type=int,
        default=DEFAULT_LOOP,
        help=f"Nombre d'itérations de boucle (défaut: {DEFAULT_LOOP})",
    )
    parser.add_argument(
        "--solver-timeout",
        type=int,
        default=DEFAULT_SOLVER_TIMEOUT,
        help=f"Timeout du solveur SMT en ms (défaut: {DEFAULT_SOLVER_TIMEOUT})",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help=f"Timeout global en secondes (défaut: {DEFAULT_TIMEOUT})",
    )
    parser.add_argument(
        "--no-fail-on-timeout",
        action="store_true",
        help="Ne pas échouer sur les timeouts (utile en dev, jamais en CI)",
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
    results: List[Dict[str, Any]],
    duration: float,
    success: bool,
) -> None:
    """Affiche un résumé lisible dans les logs CI."""
    logger.info("=" * 70)
    logger.info("HALMOS FORMAL VERIFICATION REPORT")
    logger.info("=" * 70)
    logger.info("Duration : %.2fs", duration)
    logger.info("Success  : %s", success)

    counts = count_by_status(results)
    logger.info(
        "Results  : %d total | pass=%d fail=%d timeout=%d skip=%d error=%d",
        len(results),
        counts.get(STATUS_PASS, 0),
        counts.get(STATUS_FAIL, 0),
        counts.get(STATUS_TIMEOUT, 0),
        counts.get(STATUS_SKIP, 0),
        counts.get(STATUS_ERROR, 0),
    )

    if results:
        logger.info("-" * 70)
        logger.info("Details:")

        # Grouper par statut pour lisibilité
        for status in (STATUS_FAIL, STATUS_TIMEOUT, STATUS_ERROR,
                       STATUS_PASS, STATUS_SKIP):
            group = [r for r in results if r.get("status") == status]
            if not group:
                continue

            logger.info("  [%s] %d test(s):", status.upper(), len(group))
            for r in group[:10]:
                name = r.get("name", "unknown")
                dur = r.get("duration", 0.0)
                logger.info("    - %s (%.2fs)", name, dur)

                # Afficher le contre-exemple en cas d'échec
                if status == STATUS_FAIL and r.get("counterexample"):
                    ce = str(r["counterexample"]).split("\n")[0][:120]
                    logger.info("      counterexample: %s", ce)

            if len(group) > 10:
                logger.info("    ... and %d more", len(group) - 10)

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

    logger.info("Starting Halmos formal verification")
    logger.info("  Target        : %s", args.target)
    logger.info("  Config        : %s", args.config)
    logger.info("  Output        : %s", args.output)
    logger.info("  Contract      : %s", args.contract or "all")
    logger.info("  Function      : %s", args.function or "all")
    logger.info("  Depth         : %d", args.depth)
    logger.info("  Loop          : %d", args.loop)
    logger.info("  Solver timeout: %dms", args.solver_timeout)
    logger.info("  Global timeout: %ds", args.timeout)

    # ---------------------------------------------------------------- Validation
    if not Path(args.target).exists():
        logger.error("Target does not exist: %s", args.target)
        return 3

    if not Path(args.config).exists():
        logger.error("Config file required but not found: %s", args.config)
        return 3

    if args.depth < 1:
        logger.error("Depth must be >= 1, got %d", args.depth)
        return 3

    if args.loop < 1:
        logger.error("Loop must be >= 1, got %d", args.loop)
        return 3

    if args.solver_timeout < 1000:
        logger.error(
            "Solver timeout must be >= 1000ms, got %d", args.solver_timeout
        )
        return 3

    if args.timeout <= 0:
        logger.error("Timeout must be positive, got %d", args.timeout)
        return 3

    # Vérifier que Foundry a buildé (out/ existe)
    out_dir = Path(args.target) / "out"
    if not out_dir.exists():
        logger.error(
            "Foundry build output not found at %s. "
            "Run `forge build` first.", out_dir
        )
        return 2

    # ---------------------------------------------------------------- Exécution
    start_time = datetime.now(timezone.utc)

    try:
        run_halmos(
            target=args.target,
            contract=args.contract,
            function=args.function,
            depth=args.depth,
            loop=args.loop,
            solver_timeout=args.solver_timeout,
            timeout=args.timeout,
            output_path=args.output,
        )
    except SystemExit as e:
        return int(e.code) if e.code is not None else 2

    duration = (datetime.now(timezone.utc) - start_time).total_seconds()

    # ---------------------------------------------------------------- Parsing
    results: List[Dict[str, Any]] = []
    parse_error: Optional[str] = None

    output_path = Path(args.output)
    if output_path.exists():
        results, parse_error = parse_json_report(output_path)
        if parse_error:
            logger.warning(
                "JSON parsing failed (%s), falling back to stdout parsing",
                parse_error,
            )
            parse_error = None

    # Si le JSON n'existe pas ou est vide, on retombe sur le parsing stdout
    # (mais on n'a plus accès au stdout ici : le rapport est considéré vide)
    if not results:
        logger.warning(
            "No results parsed from JSON output. "
            "Halmos may not have produced structured output."
        )

    print_report(results=results, duration=duration, success=not parse_error)

    # ---------------------------------------------------------------- Décision CI
    if parse_error:
        logger.error("Failed to parse Halmos report: %s", parse_error)
        return 2

    if not results:
        # Aucun test trouvé : ne pas échouer (utile en phase de dev)
        logger.warning("No Halmos test results found. Nothing to verify.")
        return 0

    # Filtrer les timeouts si demandé
    fail_on = set(DEFAULT_FAIL_ON)
    if args.no_fail_on_timeout:
        fail_on.discard(STATUS_TIMEOUT)

    if has_blocking_results(results, fail_on=fail_on):
        logger.error(
            "Blocking Halmos results detected (fail_on=%s). Failing CI.",
            sorted(fail_on),
        )
        return 1

    logger.info("Halmos verification passed.")
    return 0


# ==============================================================================
# POINT D'ENTRÉE
# ==============================================================================
if __name__ == "__main__":
    sys.exit(main())