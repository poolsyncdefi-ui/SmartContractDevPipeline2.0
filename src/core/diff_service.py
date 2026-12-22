# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Diff Service
# ==============================================================================
# Fichier: src/core/diff_service.py
# Description: Calcul de diffs side-by-side pour la revue HITL.
#
# Le dashboard doit montrer le code genere face au code de reference
# (branche master / version precedente) avec les modifications mises en
# evidence. Ce module produit une structure ligne-a-ligne exploitable par
# une UI "side-by-side" :
#
#   {"rows": [{"left": "a", "right": "a", "type": "equal"},
#             {"left": "old", "right": None, "type": "removed"},
#             {"left": None, "right": "new", "type": "added"}, ...],
#    "stats": {"added": 1, "removed": 1, "unchanged": 1}}
#
# Aucun dependance externe : s'appuie sur `difflib`.
# ==============================================================================

from __future__ import annotations

import difflib
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional


@dataclass
class DiffRow:
    """Une ligne du diff side-by-side."""

    left: Optional[str]
    right: Optional[str]
    left_number: Optional[int]
    right_number: Optional[int]
    type: str  # equal | added | removed | changed

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SideBySideDiff:
    """Resultat complet d'un diff side-by-side."""

    rows: List[DiffRow]
    added: int
    removed: int
    unchanged: int
    left_name: str = "old"
    right_name: str = "new"

    @property
    def has_changes(self) -> bool:
        """True si au moins une ligne a change."""
        return self.added > 0 or self.removed > 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rows": [r.to_dict() for r in self.rows],
            "stats": {
                "added": self.added,
                "removed": self.removed,
                "unchanged": self.unchanged,
            },
            "has_changes": self.has_changes,
            "left_name": self.left_name,
            "right_name": self.right_name,
        }


def build_side_by_side_diff(
    left_text: str,
    right_text: str,
    left_name: str = "old",
    right_name: str = "new",
) -> SideBySideDiff:
    """
    Construit un diff side-by-side entre deux versions de code.

    Args:
        left_text: Version de reference (master).
        right_text: Version proposee (code genere).
        left_name: Libelle de la colonne gauche.
        right_name: Libelle de la colonne droite.

    Returns:
        SideBySideDiff: Lignes alignees et statistiques.
    """
    left_lines = (left_text or "").splitlines()
    right_lines = (right_text or "").splitlines()

    matcher = difflib.SequenceMatcher(None, left_lines, right_lines)
    rows: List[DiffRow] = []
    added = removed = unchanged = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                rows.append(DiffRow(
                    left=left_lines[i1 + offset],
                    right=right_lines[j1 + offset],
                    left_number=i1 + offset + 1,
                    right_number=j1 + offset + 1,
                    type="equal",
                ))
                unchanged += 1

        elif tag == "delete":
            for i in range(i1, i2):
                rows.append(DiffRow(
                    left=left_lines[i], right=None,
                    left_number=i + 1, right_number=None, type="removed",
                ))
                removed += 1

        elif tag == "insert":
            for j in range(j1, j2):
                rows.append(DiffRow(
                    left=None, right=right_lines[j],
                    left_number=None, right_number=j + 1, type="added",
                ))
                added += 1

        elif tag == "replace":
            # Apparier les lignes de part et d'autre : une ligne modifiee
            # apparait sur la meme rangee (type "changed") ; l'excedent
            # d'un cote produit des ajouts/suppressions.
            left_chunk = left_lines[i1:i2]
            right_chunk = right_lines[j1:j2]
            paired = min(len(left_chunk), len(right_chunk))

            for k in range(paired):
                rows.append(DiffRow(
                    left=left_chunk[k], right=right_chunk[k],
                    left_number=i1 + k + 1, right_number=j1 + k + 1,
                    type="changed",
                ))
                added += 1
                removed += 1

            for k in range(paired, len(left_chunk)):
                rows.append(DiffRow(
                    left=left_chunk[k], right=None,
                    left_number=i1 + k + 1, right_number=None, type="removed",
                ))
                removed += 1

            for k in range(paired, len(right_chunk)):
                rows.append(DiffRow(
                    left=None, right=right_chunk[k],
                    left_number=None, right_number=j1 + k + 1, type="added",
                ))
                added += 1

    return SideBySideDiff(
        rows=rows,
        added=added,
        removed=removed,
        unchanged=unchanged,
        left_name=left_name,
        right_name=right_name,
    )


def unified_diff_lines(
    left_text: str,
    right_text: str,
    left_name: str = "old",
    right_name: str = "new",
) -> List[str]:
    """
    Produit un diff unifie classique (format `---/+++`).

    Args:
        left_text: Version de reference.
        right_text: Version proposee.
        left_name: Libelle de la version de reference.
        right_name: Libelle de la version proposee.

    Returns:
        List[str]: Lignes du diff unifie.
    """
    return list(difflib.unified_diff(
        (left_text or "").splitlines(),
        (right_text or "").splitlines(),
        fromfile=left_name,
        tofile=right_name,
        lineterm="",
    ))


__all__ = [
    "DiffRow",
    "SideBySideDiff",
    "build_side_by_side_diff",
    "unified_diff_lines",
]