# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Diff Router
# ==============================================================================
# Fichier: src/api/routers/diffs.py
# Description: Routes API pour la revue HITL (diff side-by-side).
#
#   - GET /api/tasks/{task_id}/diff       : diff du code genere vs reference
#   - GET /api/diffs/{task_id}/unified    : diff unifie classique
#
# Les deux endpoints alimentent l'UI "Side-by-Side" decrite par la spec V6 §7.
# ==============================================================================

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.diff_service import build_side_by_side_diff, unified_diff_lines
from src.core.structured_logger import LogLevel, StructuredLogger
from src.db.database import get_async_db
from src.models.task import TaskModel

logger = logging.getLogger(__name__)
router = APIRouter(tags=["diffs"])

_router_logger = StructuredLogger(
    component_name="DiffsRouter",
    log_level=LogLevel.INFO,
)


def _extract_generated_code(task: TaskModel) -> str:
    """
    Extrait le code genere d'une tache.

    La forme du resultat varie selon l'agent : `code`, `contract_code`,
    `solidity_code` ou `generated_code`. On prend la premiere presente.

    Args:
        task: Tache persistee.

    Returns:
        str: Code genere (chaine vide si absent).
    """
    result = task.result
    if not isinstance(result, dict):
        return ""
    for key in ("code", "contract_code", "solidity_code", "generated_code"):
        value = result.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


@router.get("/{task_id}", response_model=Dict[str, Any])
async def get_task_diff(
    task_id: str,
    reference: Optional[str] = Query(
        None,
        description="Code de reference (master). Si absent, le code genere est compare a une version vide.",
    ),
    session: AsyncSession = Depends(get_async_db),
):
    """
    Retourne le diff side-by-side du code genere d'une tache.

    Args:
        task_id: Identifiant de la tache.
        reference: Code de reference a comparer (optionnel).

    Returns:
        dict: `rows` (lignes alignees), `stats`, `has_changes`.
    """
    task = await session.get(TaskModel, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} not found",
        )

    right_text = _extract_generated_code(task)
    if not right_text:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} has no generated code to diff",
        )

    left_text = reference or ""
    diff = build_side_by_side_diff(
        left_text=left_text,
        right_text=right_text,
        left_name="reference",
        right_name="generated",
    )
    return diff.to_dict()


@router.get("/{task_id}/unified", response_model=Dict[str, Any])
async def get_task_unified_diff(
    task_id: str,
    reference: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_async_db),
):
    """Retourne le diff unifie (`---/+++`) du code genere d'une tache."""
    task = await session.get(TaskModel, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} not found",
        )

    right_text = _extract_generated_code(task)
    if not right_text:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} has no generated code to diff",
        )

    lines = unified_diff_lines(reference or "", right_text,
                               left_name="reference", right_name="generated")
    return {"lines": lines, "line_count": len(lines)}


__all__ = ["router"]