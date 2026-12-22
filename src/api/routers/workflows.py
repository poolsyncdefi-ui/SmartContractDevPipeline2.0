# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Workflows Router
# ==============================================================================
# Fichier: src/api/routers/workflows.py
# Description: Routes API pour l'execution et le suivi des workflows.
#
# Expose le `PipelineService` :
#   - POST /api/workflows/execute      : execute le DAG d'un projet
#   - POST /api/workflows/plan         : planifie (ArchitectAgent) un projet
#   - GET  /api/workflows/{id}         : etat d'une execution
#   - GET  /api/workflows/             : executions recentes
# ==============================================================================

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.requests import ExecuteWorkflowRequest
from src.api.schemas.responses import (
    PaginatedResponse,
    SuccessResponse,
    WorkflowStatusResponse,
)
from src.api.services.pipeline_service import pipeline_service
from src.core.structured_logger import LogLevel, StructuredLogger
from src.db.database import get_async_db
from src.models.project import ProjectModel

logger = logging.getLogger(__name__)
router = APIRouter(tags=["workflows"])

_router_logger = StructuredLogger(
    component_name="WorkflowsRouter",
    log_level=LogLevel.INFO,
)


def _execution_to_status(execution: Any) -> WorkflowStatusResponse:
    """Convertit un `ExecutionResult` en reponse d'API."""
    return WorkflowStatusResponse(
        workflow_id=execution.workflow_id,
        status=execution.status,
        running=execution.status == "running",
        completed_tasks=execution.completed,
        total_tasks=execution.total,
        progress=(
            (execution.completed / execution.total * 100)
            if execution.total
            else 0.0
        ),
        current_task=None,
        current_task_name=None,
        error=execution.error,
        started_at=None,
        duration=execution.duration,
    )


# ==============================================================================
# EXECUTION
# ==============================================================================

@router.post("/execute", response_model=WorkflowStatusResponse)
async def execute_workflow(
    request: ExecuteWorkflowRequest,
    session: AsyncSession = Depends(get_async_db),
):
    """
    Execute le DAG de taches d'un projet.

    Instancie les agents requis, lance le WorkflowEngine sur les taches
    persistees, puis renvoie le bilan d'execution.
    """
    _router_logger.log_info(
        f"Executing workflow for project: {request.project_id}",
        "workflow_execute_start",
        project_id=request.project_id,
    )

    project = await session.get(ProjectModel, request.project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {request.project_id} not found",
        )

    try:
        execution = await pipeline_service.execute_project(
            project_id=request.project_id,
            session=session,
        )
    except Exception as exc:
        _router_logger.log_error(
            f"Workflow execution failed: {exc}",
            exc,
            "workflow_execute_failed",
            project_id=request.project_id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Workflow execution failed: {exc}",
        )

    _router_logger.log_info(
        f"Workflow {execution.workflow_id} finished: {execution.status}",
        "workflow_execute_complete",
        workflow_id=execution.workflow_id,
        completed=execution.completed,
        failed=execution.failed,
    )
    return _execution_to_status(execution)


@router.post("/plan", response_model=SuccessResponse)
async def plan_project(
    project_id: str = Query(..., description="ID du projet a planifier"),
    session: AsyncSession = Depends(get_async_db),
):
    """
    Planifie un projet : l'ArchitectAgent analyse sa specification YAML et
    cree les taches du DAG.
    """
    project = await session.get(ProjectModel, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found",
        )

    if not project.spec_yaml:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Project has no spec_yaml to plan from",
        )

    planning = await pipeline_service.plan_project(
        project_id=project_id,
        spec_yaml=project.spec_yaml,
        project_name=project.name,
        session=session,
    )

    if not planning.success:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=planning.error or "Planning failed",
        )

    return SuccessResponse(
        success=True,
        message=f"Planned {len(planning.tasks_created)} tasks",
        data=planning.to_dict(),
    )


# ==============================================================================
# CONSULTATION
# ==============================================================================

@router.get("/", response_model=PaginatedResponse[WorkflowStatusResponse])
async def list_workflows(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """Liste les executions de workflow connues (les plus recentes d'abord)."""
    executions = pipeline_service.list_executions(limit=page * page_size)
    total = len(executions)
    start = (page - 1) * page_size
    items = [
        _execution_to_status(e) for e in executions[start:start + page_size]
    ]
    total_pages = max(1, (total + page_size - 1) // page_size)

    return PaginatedResponse[WorkflowStatusResponse](
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        has_next=page < total_pages,
        has_previous=page > 1,
    )


@router.get("/{workflow_id}", response_model=WorkflowStatusResponse)
async def get_workflow(workflow_id: str):
    """Retourne l'etat de la derniere execution d'un workflow."""
    execution = pipeline_service.get_execution(workflow_id)
    if execution is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow {workflow_id} not found",
        )
    return _execution_to_status(execution)


__all__ = ["router"]