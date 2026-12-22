# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Web Dashboard
# ==============================================================================
# Fichier: src/api/web_dashboard.py
# Description: Serveur FastAPI principal avec routes, WebSockets et documentation.
#              Point d'entrée de l'API REST.
#              Support des middlewares, CORS, rate limiting et monitoring.
#              Version refactorisée avec logger structuré et horodatages timezone-aware.
# ==============================================================================

from fastapi import FastAPI, APIRouter, Depends, HTTPException, status, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware
from contextlib import asynccontextmanager
import logging
import time
import asyncio
import uvicorn
from typing import Dict, Any, Optional
from datetime import datetime, timezone

from src.config.settings import settings
from src.api.routers import artifacts, diffs, projects, security, tasks, workflows
from src.api.websockets import notifier
from src.db.database import check_db_connection, close_db_connection, get_async_db
from src.core.exceptions import PipelineError
from src.core.structured_logger import StructuredLogger, LogLevel, LogCategory
from src.core.status_manager import normalize_status
from src.llm.ollama_client import OllamaClient
from src.persistence.knowledge_base import KnowledgeBase
from src.models.task import TaskModel, TaskState
from src.models.project import ProjectModel
from sqlalchemy import select, func

# ==============================================================================
# CONFIGURATION DU LOGGING & TEMPS DE DÉMARRAGE
# ==============================================================================

logger = logging.getLogger(__name__)
_START_TIME = time.time()

# Logger structuré pour l'application
_app_logger = StructuredLogger(
    component_name="WebDashboard",
    log_level=LogLevel.INFO
)


# ==============================================================================
# MIDDLEWARE
# ==============================================================================

class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """
    Middleware de logging des requêtes avec métriques.

    Hérite de `BaseHTTPMiddleware` : `app.add_middleware()` attend une classe
    dont le constructeur prend `app` et qui expose la signature ASGI
    `(scope, receive, send)`. Un middleware « nu » avec
    `__call__(request, call_next)` provoquait
    `TypeError: takes 3 positional arguments but 4 were given`.
    """
    async def dispatch(self, request: Request, call_next):
        start_time = time.time()
        response = await call_next(request)
        duration = time.time() - start_time
        
        # Logging structuré
        _app_logger.log_info(
            f"{request.method} {request.url.path}",
            "http_request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration * 1000,
            client=request.client.host if request.client else "unknown"
        )
        
        # Ajout des headers de performance
        response.headers["X-Response-Time"] = f"{duration:.3f}s"
        
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Middleware de rate limiting simple.

    Hérite de `BaseHTTPMiddleware` pour être compatible avec
    `app.add_middleware(RateLimitMiddleware, ...)` (signature ASGI).
    """
    def __init__(self, app, requests_per_minute: int = 60):
        super().__init__(app)
        self.requests_per_minute = requests_per_minute
        self._clients: Dict[str, list] = {}

    async def dispatch(self, request: Request, call_next):
        client_ip = request.client.host if request.client else "unknown"
        now = time.time()
        
        # Nettoyer les anciennes requêtes
        if client_ip in self._clients:
            self._clients[client_ip] = [
                t for t in self._clients[client_ip]
                if now - t < 60
            ]
        else:
            self._clients[client_ip] = []
        
        # Vérifier la limite
        if len(self._clients[client_ip]) >= self.requests_per_minute:
            _app_logger.log_warning(
                f"Rate limit exceeded for {client_ip}",
                "rate_limit_exceeded",
                client_ip=client_ip,
                requests_count=len(self._clients[client_ip])
            )
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "error": {
                        "code": "RATE_LIMIT_EXCEEDED",
                        "message": "Too many requests. Please try again later.",
                        "timestamp": datetime.now(timezone.utc).isoformat()
                    }
                }
            )
        
        # Ajouter la requête
        self._clients[client_ip].append(now)
        
        return await call_next(request)


# ==============================================================================
# LIFECYCLE
# ==============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Gestionnaire de cycle de vie de l'application.
    """
    # Démarrage
    _app_logger.log_info("Starting Smart Contract Dev Pipeline API...", "startup_begin")
    logger.info("🚀 Starting Smart Contract Dev Pipeline API...")
    start_time = time.time()
    
    # Vérifier la connexion à la base de données
    try:
        db_ok = await check_db_connection()
        if db_ok:
            _app_logger.log_info("Database connection OK", "db_connection_ok")
            logger.info("✅ Database connection OK")
        else:
            _app_logger.log_warning("Database connection failed", "db_connection_failed")
            logger.warning("⚠️ Database connection failed")
    except Exception as e:
        _app_logger.log_error("Database connection error", e, "db_connection_error")
        logger.error(f"❌ Database connection error: {e}")
    
    # Initialiser les composants
    try:
        # Client Ollama (si disponible et non mock)
        use_mock = getattr(settings.llm, 'use_mock', False)
        if not use_mock:
            ollama_client = OllamaClient()
            if await ollama_client.health_check():
                _app_logger.log_info("Ollama client OK", "ollama_ok")
                logger.info("✅ Ollama client OK")
            else:
                _app_logger.log_warning("Ollama client not available", "ollama_unavailable")
                logger.warning("⚠️ Ollama client not available")
        
        # Knowledge Base
        kb = KnowledgeBase()
        _app_logger.log_info("Knowledge Base initialized", "kb_initialized")
        logger.info("✅ Knowledge Base initialized")

        # Pont MessageBus -> WebSocket : demarre le bus d'evenements pour que
        # la progression du pipeline soit diffusee aux clients connectes.
        try:
            from src.communication.event_bridge import event_bridge

            await event_bridge.ensure_started()
            _app_logger.log_info("Event bridge started", "event_bridge_started")
            logger.info("✅ Event bridge (MessageBus -> WebSocket) started")
        except Exception as e:
            _app_logger.log_warning(
                f"Event bridge unavailable: {e}", "event_bridge_unavailable"
            )
            logger.warning(f"⚠️ Event bridge unavailable: {e}")
        
    except Exception as e:
        _app_logger.log_error("Component initialization error", e, "component_init_error")
        logger.error(f"❌ Component initialization error: {e}")
    
    startup_duration = time.time() - start_time
    _app_logger.log_info(
        f"API started in {startup_duration:.2f}s",
        "startup_completed",
        startup_duration=startup_duration
    )
    logger.info(f"🚀 API started in {startup_duration:.2f}s")
    
    yield
    
    # Arrêt
    _app_logger.log_info("Shutting down Smart Contract Dev Pipeline API...", "shutdown_begin")
    logger.info("🛑 Shutting down Smart Contract Dev Pipeline API...")
    
    # Fermer les connexions
    try:
        await close_db_connection()
        _app_logger.log_info("Database connection closed", "db_closed")
        logger.info("✅ Database connection closed")
    except Exception as e:
        _app_logger.log_error("Error closing database", e, "db_close_error")
        logger.error(f"❌ Error closing database: {e}")
    
    # Arrêter le notifier WebSocket proprement
    try:
        notifier.manager._running = False
        if notifier.manager._ping_task:
            notifier.manager._ping_task.cancel()
            try:
                await notifier.manager._ping_task
            except asyncio.CancelledError:
                pass
            notifier.manager._ping_task = None
        if notifier.manager._cleanup_task:
            notifier.manager._cleanup_task.cancel()
            try:
                await notifier.manager._cleanup_task
            except asyncio.CancelledError:
                pass
            notifier.manager._cleanup_task = None
        
        # Déconnecter tous les clients actifs
        for client_id in list(notifier.manager._clients.keys()):
            await notifier.manager.disconnect(client_id, reason="Server shutdown")
        
        _app_logger.log_info("WebSocket notifier stopped", "ws_stopped")
        logger.info("✅ WebSocket notifier stopped")
    except Exception as e:
        _app_logger.log_error("Error stopping WebSocket notifier", e, "ws_stop_error")
        logger.error(f"❌ Error stopping WebSocket notifier: {e}")

    # Arrêter le pont d'événements (MessageBus)
    try:
        from src.communication.event_bridge import event_bridge

        await event_bridge.stop()
        _app_logger.log_info("Event bridge stopped", "event_bridge_stopped")
        logger.info("✅ Event bridge stopped")
    except Exception as e:
        _app_logger.log_warning(f"Error stopping event bridge: {e}", "event_bridge_stop_error")
        logger.warning(f"⚠️ Error stopping event bridge: {e}")
    
    _app_logger.log_info("Shutdown complete", "shutdown_completed")
    logger.info("✅ Shutdown complete")


# ==============================================================================
# APPLICATION PRINCIPALE
# ==============================================================================

app = FastAPI(
    title="Smart Contract Dev Pipeline API",
    description="API for the Smart Contract Development Pipeline\n\n"
                "Features:\n"
                "- 🚀 Project and task management\n"
                "- 🔒 Security auditing and formal verification\n"
                "- 🔄 Real-time WebSocket notifications\n"
                "- 🤖 LLM integration for code generation\n"
                "- 📊 Metrics and monitoring",
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json"
)


# ==============================================================================
# MIDDLEWARES
# ==============================================================================

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=getattr(settings.api, 'cors_origins', ["*"]),
    allow_credentials=getattr(settings.api, 'cors_credentials', True),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Trusted Host (production only)
if getattr(settings, 'environment', 'development') == 'production':
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[getattr(settings.api, 'host', 'localhost'), "localhost", "127.0.0.1"]
    )

# GZip Compression
app.add_middleware(
    GZipMiddleware,
    minimum_size=1000
)

# Request Logging
app.add_middleware(RequestLoggingMiddleware)

# Rate Limiting
rate_limit_enabled = getattr(settings.security, 'rate_limit_enabled', False)
if rate_limit_enabled:
    app.add_middleware(
        RateLimitMiddleware,
        requests_per_minute=getattr(settings.security, 'rate_limit_requests', 60)
    )


# ==============================================================================
# ROUTES DE BASE
# ==============================================================================

@app.get("/", include_in_schema=False)
async def root():
    """Redirection vers la documentation."""
    return RedirectResponse(url="/api/docs")


@app.get("/api/health", response_model=Dict[str, Any])
async def health_check():
    """
    Vérification de santé de l'API.
    """
    start_time = time.time()
    
    # Vérifier la base de données
    db_ok = await check_db_connection()
    
    # Vérifier Redis (si configuré)
    redis_ok = False
    try:
        redis_url = getattr(settings.redis, 'url', None)
        if redis_url:
            import redis.asyncio as aioredis
            redis_client = await aioredis.from_url(redis_url)
            await redis_client.ping()
            await redis_client.close()
            redis_ok = True
    except Exception:
        redis_ok = False
    
    # Vérifier Ollama
    ollama_ok = False
    try:
        use_mock = getattr(settings.llm, 'use_mock', False)
        if not use_mock:
            ollama = OllamaClient()
            ollama_ok = await ollama.health_check()
        else:
            ollama_ok = True  # Mock mode considered ok
    except Exception:
        ollama_ok = False
    
    # Vérifier ChromaDB
    chroma_ok = False
    try:
        from chromadb import HttpClient
        chroma_host = getattr(settings.chroma, 'host', 'localhost')
        chroma_port = getattr(settings.chroma, 'port', 8000)
        client = HttpClient(host=chroma_host, port=chroma_port)
        client.heartbeat()
        chroma_ok = True
    except Exception:
        chroma_ok = False
    
    response_time = time.time() - start_time
    
    _app_logger.log_debug(
        "Health check executed",
        "health_check",
        db_ok=db_ok,
        redis_ok=redis_ok,
        ollama_ok=ollama_ok,
        chroma_ok=chroma_ok,
        response_time_ms=response_time * 1000
    )
    
    return {
        "status": "healthy" if db_ok else "degraded",
        "version": "2.0.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "uptime_seconds": time.time() - _START_TIME,
        "components": {
            "database": "connected" if db_ok else "disconnected",
            "redis": "connected" if redis_ok else "disconnected",
            "ollama": "connected" if ollama_ok else "disconnected",
            "chromadb": "connected" if chroma_ok else "disconnected"
        },
        "connections": {
            "websocket": notifier.manager.get_connection_count()
        },
        "response_time": response_time
    }


@app.get("/api/status")
async def get_pipeline_status():
    """
    Statut global du pipeline.
    """
    _app_logger.log_debug("Getting pipeline status", "get_status_start")
    
    try:
        async for session in get_async_db():
            # Nombre de projets
            project_count = await session.execute(
                select(func.count()).select_from(ProjectModel)
            )
            total_projects = project_count.scalar() or 0
            
            # Nombre de tâches
            task_count = await session.execute(
                select(func.count()).select_from(TaskModel)
            )
            total_tasks = task_count.scalar() or 0
            
            # Tâches terminées
            completed_count = await session.execute(
                select(func.count()).select_from(TaskModel)
                .where(TaskModel.state == TaskState.SUCCESS)
            )
            completed_tasks = completed_count.scalar() or 0
            
            # Tâches échouées
            failed_count = await session.execute(
                select(func.count()).select_from(TaskModel)
                .where(TaskModel.state.in_([TaskState.FAILED, TaskState.CIRCUIT_BROKEN]))
            )
            failed_tasks = failed_count.scalar() or 0
            break
            
        # Vérifier les composants
        db_ok = await check_db_connection()
        
        _app_logger.log_info(
            "Pipeline status retrieved",
            "get_status_completed",
            total_projects=total_projects,
            total_tasks=total_tasks
        )
        
        return {
            "status": "healthy" if db_ok else "degraded",
            "version": "2.0.0",
            "uptime_seconds": time.time() - _START_TIME,
            "active_sprints": 0,
            "total_tasks": total_tasks,
            "completed_tasks": completed_tasks,
            "failed_tasks": failed_tasks,
            "components": {
                "database": db_ok,
                "redis": True,
                "ollama": True,
                "chromadb": True
            },
            "total_projects": total_projects
        }
    except Exception as e:
        _app_logger.log_error("Error getting pipeline status", e, "get_status_failed")
        logger.error(f"Error getting pipeline status: {e}")
        return {
            "status": "unhealthy",
            "version": "2.0.0",
            "uptime_seconds": time.time() - _START_TIME,
            "active_sprints": 0,
            "total_tasks": 0,
            "completed_tasks": 0,
            "failed_tasks": 0,
            "components": {
                "database": False,
                "redis": False,
                "ollama": False,
                "chromadb": False
            },
            "total_projects": 0
        }


@app.get("/api/metrics", response_model=Dict[str, Any])
async def get_metrics():
    """
    Métriques du pipeline.
    """
    _app_logger.log_debug("Getting metrics", "get_metrics_start")
    
    metrics = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "uptime_seconds": time.time() - _START_TIME,
        "websocket_connections": notifier.manager.get_connection_count()
    }
    
    try:
        async for session in get_async_db():
            # Tâches par état
            for state in TaskState:
                count = await session.execute(
                    select(func.count()).select_from(TaskModel)
                    .where(TaskModel.state == state)
                )
                metrics[f"tasks_{state.value.lower()}"] = count.scalar() or 0
            
            # Durée moyenne des tâches
            avg_duration = await session.execute(
                select(func.avg(TaskModel.duration_seconds))
                .where(TaskModel.state == TaskState.SUCCESS)
            )
            metrics["avg_task_duration"] = float(avg_duration.scalar() or 0)
            break
            
    except Exception as e:
        _app_logger.log_error("Error getting metrics", e, "get_metrics_failed")
        logger.error(f"Error getting metrics: {e}")
    
    return metrics


# ==============================================================================
# INCLUSION DES ROUTERS
# ==============================================================================

# Routers API
app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
app.include_router(tasks.router, prefix="/api/tasks", tags=["tasks"])
app.include_router(workflows.router, prefix="/api/workflows", tags=["workflows"])
app.include_router(security.router, prefix="/api/security", tags=["security"])
app.include_router(artifacts.router, prefix="/api/artifacts", tags=["artifacts"])
app.include_router(diffs.router, prefix="/api/diffs", tags=["diffs"])

# WebSocket
app.include_router(notifier.router, tags=["websocket"])


# ==============================================================================
# GESTION DES EXCEPTIONS
# ==============================================================================

@app.exception_handler(PipelineError)
async def pipeline_error_handler(request: Request, exc: PipelineError):
    """
    Gestionnaire d'exceptions du pipeline.
    """
    _app_logger.log_error(
        f"Pipeline error: {str(exc)}",
        exc,
        "pipeline_error",
        path=request.url.path,
        method=request.method
    )
    logger.error(f"Pipeline error: {exc}", exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": {
                "code": getattr(exc, 'code', 'PIPELINE_ERROR'),
                "message": str(exc),
                "details": getattr(exc, 'details', None),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        }
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """
    Gestionnaire d'exceptions HTTP.
    """
    _app_logger.log_warning(
        f"HTTP exception: {exc.detail}",
        "http_exception",
        status_code=exc.status_code,
        path=request.url.path,
        method=request.method
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": f"HTTP_{exc.status_code}",
                "message": exc.detail,
                "details": None,
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        }
    )


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    """
    Gestionnaire d'exceptions générales.
    """
    _app_logger.log_error(
        f"Unhandled exception: {str(exc)}",
        exc,
        "unhandled_exception",
        path=request.url.path,
        method=request.method
    )
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred",
                "details": str(exc) if getattr(settings, 'debug', False) else None,
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        }
    )


# ==============================================================================
# LANCEMENT (si exécuté directement)
# ==============================================================================

if __name__ == "__main__":
    uvicorn.run(
        "src.api.web_dashboard:app",
        host=getattr(settings.api, 'host', '0.0.0.0'),
        port=getattr(settings.api, 'port', 8000),
        reload=getattr(settings.api, 'reload', False),
        log_level=getattr(settings.logging, 'level', 'info').lower()
    )