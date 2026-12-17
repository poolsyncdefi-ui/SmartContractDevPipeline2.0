#!/usr/bin/env python3
# test_imports.py
# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Import Smoke Test
# ==============================================================================
"""
Script de test des imports du pipeline.

Rôle Fonctionnel :
    Vérifie que les modules Python du pipeline sont importables.
    Distingue trois états :
        - OK      : import réussi
        - MISSING : module absent (attendu en phase de restauration)
        - BROKEN  : module présent mais import échoue (bug à corriger)

Usage :
    python test_imports.py
    python test_imports.py --strict
    python test_imports.py --verbose
    python test_imports.py --module src.agents.base.abstract_agent

Codes de sortie :
    0 : Succès (aucun module cassé)
    1 : Au moins un module présent mais cassé
    2 : Erreur interne du script

Notes :
    - Un module ABSENT n'est PAS une erreur (utile quand src/ est en cours
      de restauration).
    - Un module PRÉSENT mais dont l'import échoue EST une erreur bloquante.
    - Le mode --strict considère l'absence comme une erreur.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import sys
import traceback
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# ==============================================================================
# CONFIGURATION D'ENCODAGE (compatibilité Windows)
# ==============================================================================
# Force UTF-8 sur stdout/stderr pour éviter les UnicodeEncodeError
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ==============================================================================
# CONSTANTES
# ==============================================================================
# Liste des modules à tester (ordre logique : base → templates → factory)
DEFAULT_MODULES: List[Tuple[str, str]] = [
    # (nom du module, description courte)
    ("src.core.models", "Core models (TaskStatus, LogLevel, etc.)"),
    ("src.core.exceptions", "Core exceptions"),
    ("src.utils.structured_logger", "Structured logger"),
    ("src.communication.message_models", "Message models"),
    ("src.communication.message_bus", "Message bus"),
    ("src.agents.base.abstract_agent", "Abstract agent"),
    ("src.agents.base.skill", "Base skill"),
    ("src.agents.base.best_practice", "Base best practice"),
    ("src.agents.factory.skill_registry", "Skill registry"),
    ("src.agents.factory.agent_factory", "Agent factory"),
    ("src.agents.templates.developer_agent", "Developer agent"),
    ("src.agents.templates.architect_agent", "Architect agent"),
    ("src.security.shield_orchestrator", "Shield orchestrator"),
    ("src.api.web_dashboard", "Web dashboard API"),
]


# ==============================================================================
# MODÈLES
# ==============================================================================
class ImportStatus(str, Enum):
    """Statut d'un test d'import."""
    OK = "ok"
    MISSING = "missing"
    BROKEN = "broken"


@dataclass
class ImportResult:
    """Résultat d'un test d'import."""
    module_name: str
    description: str
    status: ImportStatus
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    traceback_str: Optional[str] = None

    @property
    def is_ok(self) -> bool:
        return self.status == ImportStatus.OK

    @property
    def is_missing(self) -> bool:
        return self.status == ImportStatus.MISSING

    @property
    def is_broken(self) -> bool:
        return self.status == ImportStatus.BROKEN


# ==============================================================================
# LOGGER MINIMAL (compatible CI, pas de dépendance externe)
# ==============================================================================
class Colors:
    """Codes ANSI pour la sortie colorée (désactivés si non-TTY)."""
    ENABLED = sys.stdout.isatty()

    GREEN = "\033[92m" if ENABLED else ""
    YELLOW = "\033[93m" if ENABLED else ""
    RED = "\033[91m" if ENABLED else ""
    BLUE = "\033[94m" if ENABLED else ""
    GRAY = "\033[90m" if ENABLED else ""
    BOLD = "\033[1m" if ENABLED else ""
    RESET = "\033[0m" if ENABLED else ""


def print_header(text: str) -> None:
    """Affiche un titre de section."""
    line = "=" * 70
    print(f"\n{Colors.BOLD}{line}{Colors.RESET}")
    print(f"{Colors.BOLD}{text}{Colors.RESET}")
    print(f"{Colors.BOLD}{line}{Colors.RESET}")


def print_result(result: ImportResult, verbose: bool = False) -> None:
    """Affiche le résultat d'un import."""
    if result.is_ok:
        icon = f"{Colors.GREEN}[OK]{Colors.RESET}"
        color = Colors.GREEN
    elif result.is_missing:
        icon = f"{Colors.YELLOW}[--]{Colors.RESET}"
        color = Colors.YELLOW
    else:  # BROKEN
        icon = f"{Colors.RED}[KO]{Colors.RESET}"
        color = Colors.RED

    print(f"  {icon} {color}{result.module_name}{Colors.RESET}")
    print(f"       {Colors.GRAY}{result.description}{Colors.RESET}")

    if result.error_type and not result.is_ok:
        print(
            f"       {Colors.GRAY}→ {result.error_type}: "
            f"{result.error_message}{Colors.RESET}"
        )

    if verbose and result.traceback_str and not result.is_ok:
        print(f"       {Colors.GRAY}Traceback:{Colors.RESET}")
        for line in result.traceback_str.splitlines():
            print(f"       {Colors.GRAY}{line}{Colors.RESET}")


# ==============================================================================
# LOGIQUE DE TEST D'IMPORT
# ==============================================================================
def test_import(module_name: str, description: str) -> ImportResult:
    """
    Teste l'import d'un module.

    Distingue :
        - Module absent (ImportError / ModuleNotFoundError sans cause profonde)
        - Module présent mais cassé (SyntaxError, ImportError de dépendance, etc.)

    Args:
        module_name: Nom complet du module (ex: 'src.core.models').
        description: Description courte pour l'affichage.

    Returns:
        ImportResult: Résultat du test.
    """
    # Étape 1 : le module est-il trouvable ?
    try:
        spec = importlib.util.find_spec(module_name)
    except (ImportError, ModuleNotFoundError, ValueError) as e:
        # find_spec peut lever si un module parent est cassé
        return ImportResult(
            module_name=module_name,
            description=description,
            status=ImportStatus.BROKEN,
            error_type=type(e).__name__,
            error_message=str(e),
            traceback_str=traceback.format_exc(),
        )

    if spec is None:
        # Le module n'existe pas du tout → MISSING
        return ImportResult(
            module_name=module_name,
            description=description,
            status=ImportStatus.MISSING,
            error_type="ModuleNotFoundError",
            error_message="Module not found in sys.path",
        )

    # Étape 2 : le module existe, on tente l'import réel
    try:
        importlib.import_module(module_name)
        return ImportResult(
            module_name=module_name,
            description=description,
            status=ImportStatus.OK,
        )
    except ImportError as e:
        # ImportError à ce stade = problème dans le module ou ses dépendances
        # MAIS on doit distinguer : est-ce une dépendance Python externe
        # manquante (ex: pydantic) ou un module interne cassé ?
        error_msg = str(e)

        # Si c'est un module interne (src.*) qui est absent, c'est MISSING
        if "src." in error_msg and "No module named" in error_msg:
            return ImportResult(
                module_name=module_name,
                description=description,
                status=ImportStatus.MISSING,
                error_type="ImportError",
                error_message=error_msg,
            )

        # Sinon, c'est un vrai problème → BROKEN
        return ImportResult(
            module_name=module_name,
            description=description,
            status=ImportStatus.BROKEN,
            error_type=type(e).__name__,
            error_message=error_msg,
            traceback_str=traceback.format_exc(),
        )
    except SyntaxError as e:
        return ImportResult(
            module_name=module_name,
            description=description,
            status=ImportStatus.BROKEN,
            error_type="SyntaxError",
            error_message=f"{e.msg} (line {e.lineno})",
            traceback_str=traceback.format_exc(),
        )
    except Exception as e:
        # Toute autre erreur (AttributeError, ValueError au niveau module, etc.)
        return ImportResult(
            module_name=module_name,
            description=description,
            status=ImportStatus.BROKEN,
            error_type=type(e).__name__,
            error_message=str(e),
            traceback_str=traceback.format_exc(),
        )


def ensure_project_root_in_path() -> None:
    """
    S'assure que la racine du projet est dans sys.path.

    Permet d'exécuter le script depuis n'importe quel répertoire.
    """
    project_root = Path(__file__).resolve().parent
    root_str = str(project_root)

    if root_str not in sys.path:
        sys.path.insert(0, root_str)


# ==============================================================================
# RAPPORT
# ==============================================================================
@dataclass
class TestReport:
    """Rapport consolidé du test d'imports."""
    results: List[ImportResult] = field(default_factory=list)

    @property
    def ok_count(self) -> int:
        return sum(1 for r in self.results if r.is_ok)

    @property
    def missing_count(self) -> int:
        return sum(1 for r in self.results if r.is_missing)

    @property
    def broken_count(self) -> int:
        return sum(1 for r in self.results if r.is_broken)

    @property
    def total(self) -> int:
        return len(self.results)

    def has_broken(self) -> bool:
        return self.broken_count > 0

    def has_missing(self) -> bool:
        return self.missing_count > 0

    def print_summary(self) -> None:
        """Affiche le résumé."""
        print_header("RÉSUMÉ")
        print(f"  Total    : {self.total}")
        print(f"  {Colors.GREEN}OK      : {self.ok_count}{Colors.RESET}")
        print(f"  {Colors.YELLOW}MISSING : {self.missing_count}{Colors.RESET}")
        print(f"  {Colors.RED}BROKEN  : {self.broken_count}{Colors.RESET}")

        if self.has_broken():
            print(
                f"\n  {Colors.RED}{Colors.BOLD}"
                f"Modules cassés détectés :{Colors.RESET}"
            )
            for r in self.results:
                if r.is_broken:
                    print(
                        f"    {Colors.RED}[KO]{Colors.RESET} "
                        f"{r.module_name} → {r.error_type}: "
                        f"{r.error_message}"
                    )

        if self.has_missing():
            print(
                f"\n  {Colors.YELLOW}"
                f"Modules absents (à restaurer) :{Colors.RESET}"
            )
            for r in self.results:
                if r.is_missing:
                    print(
                        f"    {Colors.YELLOW}[--]{Colors.RESET} "
                        f"{r.module_name}"
                    )


# ==============================================================================
# ARGUMENTS CLI
# ==============================================================================
def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse les arguments de la ligne de commande."""
    parser = argparse.ArgumentParser(
        description=(
            "Test des imports Python du Smart Contract Dev Pipeline"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python test_imports.py
  python test_imports.py --strict
  python test_imports.py --verbose
  python test_imports.py --module src.core.models
        """,
    )
    parser.add_argument(
        "--module",
        "-m",
        action="append",
        default=None,
        help=(
            "Tester uniquement ce module (répétable). "
            "Si absent, teste toute la liste par défaut."
        ),
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help=(
            "Mode strict : considérer les modules absents comme des erreurs. "
            "Utile en CI quand src/ est censé être complet."
        ),
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Afficher les tracebacks complets pour les modules cassés",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Désactiver la sortie colorée",
    )
    return parser.parse_args(argv)


# ==============================================================================
# MAIN
# ==============================================================================
def main(argv: Optional[List[str]] = None) -> int:
    """
    Point d'entrée principal.

    Returns:
        int: Code de sortie :
             0 = succès
             1 = modules cassés
             2 = erreur interne
    """
    args = parse_args(argv)

    # Désactiver les couleurs si demandé
    if args.no_color:
        Colors.ENABLED = False
        Colors.GREEN = Colors.YELLOW = Colors.RED = ""
        Colors.BLUE = Colors.GRAY = Colors.BOLD = Colors.RESET = ""

    # S'assurer que la racine du projet est dans sys.path
    ensure_project_root_in_path()

    # Construire la liste des modules à tester
    if args.module:
        modules_to_test: List[Tuple[str, str]] = [
            (m, "custom module") for m in args.module
        ]
    else:
        modules_to_test = list(DEFAULT_MODULES)

    print_header("TEST DES IMPORTS DU PIPELINE")
    print(f"  Python  : {sys.version.split()[0]}")
    print(f"  Root    : {Path(__file__).resolve().parent}")
    print(f"  Modules : {len(modules_to_test)}")
    print(f"  Mode    : {'STRICT' if args.strict else 'NORMAL'}")

    # ---------------------------------------------------------------- Exécution
    report = TestReport()

    print_header("RÉSULTATS")
    for module_name, description in modules_to_test:
        result = test_import(module_name, description)
        report.results.append(result)
        print_result(result, verbose=args.verbose)

    # ---------------------------------------------------------------- Résumé
    report.print_summary()

    # ---------------------------------------------------------------- Décision
    if report.has_broken():
        print(
            f"\n{Colors.RED}{Colors.BOLD}"
            f"ÉCHEC : {report.broken_count} module(s) cassé(s)"
            f"{Colors.RESET}\n"
        )
        return 1

    if args.strict and report.has_missing():
        print(
            f"\n{Colors.RED}{Colors.BOLD}"
            f"ÉCHEC (mode strict) : {report.missing_count} module(s) absent(s)"
            f"{Colors.RESET}\n"
        )
        return 1

    if report.has_missing():
        print(
            f"\n{Colors.YELLOW}{Colors.BOLD}"
            f"SUCCÈS PARTIEL : {report.missing_count} module(s) absent(s) "
            f"(tolérés en mode normal)"
            f"{Colors.RESET}\n"
        )
        return 0

    print(
        f"\n{Colors.GREEN}{Colors.BOLD}"
        f"SUCCÈS : tous les modules sont importables"
        f"{Colors.RESET}\n"
    )
    return 0


# ==============================================================================
# POINT D'ENTRÉE
# ==============================================================================
if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrompu par l'utilisateur.", file=sys.stderr)
        sys.exit(130)
    except Exception as e:
        print(f"\nErreur interne : {e}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(2)