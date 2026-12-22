# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Artifacts Router
# ==============================================================================
# Fichier: src/api/routers/artifacts.py
# Description: Routes API pour la consultation des artefacts produits.
#
#   - GET /api/artifacts/            : liste paginee (filtres type/tache/projet)
#   - GET /api/artifacts/{id}        : detail d'un artefact
# ==============================================================================

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.responses import (
    ArtifactDetailResponse,
    ArtifactSummaryResponse,
    PaginatedResponse,
)
from src.core.structured_logger import LogLevel, StructuredLogger
from src.db.database import get_async_db
from src.persistence.models_orm import Artifact

logger = logging.getLogger(__name__)
router = APIRouter(tags=["artifacts"])

_router_logger = StructuredLogger(
    component_name="ArtifactsRouter",
    log_level=LogLevel.INFO,
)


def _to_summary(artifact: Artifact) -> ArtifactSummaryResponse:
    """Construit le resume d'un artefact."""
    return ArtifactSummaryResponse(
        id=artifact.id,
        type=str(artifact.type or "other"),
        name=artifact.name or "",
        version=artifact.version or "1.0.0",
        created_at=(
            artifact.created_at.isoformat() if artifact.created_at else ""
        ),
        task_id=artifact.task_id,
        tags=(artifact.meta_data or {}).get("tags", []),
    )


def _to_detail(artifact: Artifact) -> ArtifactDetailResponse:
    """Construit le detail d'un artefact."""
    content = artifact.content or ""
    summary = _to_summary(artifact)
    return ArtifactDetailResponse(
        **summary.model_dump(),
        content_preview=content[:500],
        content_length=len(content),
        metadata=artifact.meta_data or {},
        vector_dimensions=(
            len(artifact.vector.split(",")) if artifact.vector else None
        ),
    )


@router.get("/", response_model=PaginatedResponse[ArtifactSummaryResponse])
async def list_artifacts(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    artifact_type: Optional[str] = Query(None, description="Filtre par type"),
    task_id: Optional[str] = Query(None, description="Filtre par tache"),
    project_id: Optional[str] = Query(None, description="Filtre par projet"),
    session: AsyncSession = Depends(get_async_db),
):
    """Liste les artefacts produits, filtres et pagines."""
    conditions = []
    if artifact_type:
        conditions.append(Artifact.type == artifact_type)
    if task_id:
        conditions.append(Artifact.task_id == task_id)
    if project_id:
        conditions.append(Artifact.project_id == project_id)

    count_stmt = select(func.count()).select_from(Artifact)
    stmt = select(Artifact)
    for cond in conditions:
        count_stmt = count_stmt.where(cond)
        stmt = stmt.where(cond)

    total = (await session.execute(count_stmt)).scalar() or 0
    stmt = (
        stmt.order_by(desc(Artifact.created_at))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await session.execute(stmt)).scalars().all()

    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse[ArtifactSummaryResponse](
        items=[_to_summary(a) for a in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        has_next=page < total_pages,
        has_previous=page > 1,
    )


@router.get("/{artifact_id}", response_model=ArtifactDetailResponse)
async def get_artifact(
    artifact_id: str,
    session: AsyncSession = Depends(get_async_db),
):
    """Retourne le detail d'un artefact."""
    artifact = await session.get(Artifact, artifact_id)
    if artifact is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Artifact {artifact_id} not found",
        )
    return _to_detail(artifact)


__all__ = ["router"]