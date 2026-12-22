# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Security Router
# ==============================================================================
# Fichier: src/api/routers/security.py
# Description: Routes API pour les audits de securite.
#
# Expose le ShieldOrchestrator (outils reels : Slither, Halmos, Forge) :
#   - POST /api/security/audit    : audit d'un code Solidity
#   - GET  /api/security/reports  : derniers audits
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, status

from src.api.schemas.requests import SecurityAuditRequest
from src.api.schemas.responses import SecurityAuditResponse, VulnerabilityResponse
from src.core.structured_logger import LogLevel, StructuredLogger
from src.security.shield_orchestrator import SecurityShield, ShieldConfig

logger = logging.getLogger(__name__)
router = APIRouter(tags=["security"])

_router_logger = StructuredLogger(
    component_name="SecurityRouter",
    log_level=LogLevel.INFO,
)

#: Derniers audits realises (en memoire, limite glissante)
_RECENT_AUDITS: List[Dict[str, Any]] = []
_MAX_RECENT = 50

#: Correspondance niveau d'audit -> couches actives
_LEVEL_CONFIG: Dict[str, Dict[str, bool]] = {
    "level_1": {
        "enable_static_analysis": True,
        "enable_dependency_check": True,
        "enable_fuzzing": False,
        "enable_formal_verification": False,
    },
    "level_2": {
        "enable_static_analysis": True,
        "enable_dependency_check": True,
        "enable_fuzzing": True,
        "enable_formal_verification": False,
    },
    "level_3": {
        "enable_static_analysis": True,
        "enable_dependency_check": True,
        "enable_fuzzing": True,
        "enable_formal_verification": False,
    },
    "level_4": {
        "enable_static_analysis": True,
        "enable_dependency_check": True,
        "enable_fuzzing": True,
        "enable_formal_verification": True,
    },
    "full": {
        "enable_static_analysis": True,
        "enable_dependency_check": True,
        "enable_fuzzing": True,
        "enable_formal_verification": True,
    },
}


def _build_shield(level: str, output_dir: Optional[str] = None) -> SecurityShield:
    """Construit un SecurityShield selon le niveau d'audit demande."""
    flags = _LEVEL_CONFIG.get(level, _LEVEL_CONFIG["full"])
    config = ShieldConfig(
        **flags,
        generate_json_report=False,
        generate_markdown_report=False,
        output_dir=output_dir or tempfile.gettempdir(),
    )
    return SecurityShield(config)


def _to_vulnerability(finding: Any) -> VulnerabilityResponse:
    """
    Convertit un finding (dict du ShieldOrchestrator ou objet) en
    `VulnerabilityResponse`.
    """
    if isinstance(finding, dict):
        severity = finding.get("severity", "unknown")
        return VulnerabilityResponse(
            id=str(finding.get("id") or ""),
            type=str(finding.get("cwe_id") or "security"),
            severity=str(severity),
            title=str(finding.get("title") or ""),
            description=str(finding.get("description") or ""),
            location=str(finding.get("location") or ""),
            line_start=finding.get("line"),
            line_end=finding.get("line"),
            impact=str(finding.get("description") or ""),
            remediation=str(finding.get("recommendation") or ""),
        )

    severity = getattr(finding, "severity", "unknown")
    severity_value = getattr(severity, "value", severity)
    return VulnerabilityResponse(
        id=getattr(finding, "id", "") or "",
        type=getattr(finding, "cwe_id", None) or "security",
        severity=str(severity_value),
        title=getattr(finding, "title", "") or "",
        description=getattr(finding, "description", "") or "",
        location=getattr(finding, "location", "") or "",
        line_start=getattr(finding, "line", None),
        line_end=getattr(finding, "line", None),
        impact=getattr(finding, "description", "") or "",
        remediation=getattr(finding, "recommendation", "") or "",
    )


@router.post("/audit", response_model=SecurityAuditResponse)
async def run_security_audit(request: SecurityAuditRequest):
    """
    Execute un audit de securite sur un code Solidity.

    Ecrit le code dans un repertoire temporaire puis lance le
    ShieldOrchestrator avec les outils reels.
    """
    audit_id = uuid.uuid4().hex[:12]
    _router_logger.log_info(
        f"Security audit requested: {request.contract_name}",
        "security_audit_start",
        audit_id=audit_id,
        # `audit_level` : `level` est reserve au 1er parametre de log_event
        audit_level=request.level,
    )

    with tempfile.TemporaryDirectory(prefix="audit_") as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "foundry.toml").write_text(
            '[profile.default]\nsrc = "src"\nout = "out"\nlibs = ["lib"]\ntest = "test"\n',
            encoding="utf-8",
        )
        contract = root / "src" / f"{request.contract_name or 'Contract'}.sol"
        contract.write_text(request.code, encoding="utf-8")

        shield = _build_shield(request.level, output_dir=str(root / "reports"))

        try:
            result = await shield.run_full_audit(
                contract_path=contract,
                contract_name=request.contract_name or "Contract",
                task_id=audit_id,
            )
        except Exception as exc:
            _router_logger.log_error(
                f"Security audit failed: {exc}",
                exc,
                "security_audit_failed",
                audit_id=audit_id,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Security audit failed: {exc}",
            )

    vulnerabilities = result.get("vulnerabilities", [])
    severity_counts: Dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for v in vulnerabilities:
        sev = str(v.get("severity", "")).lower()
        if sev in severity_counts:
            severity_counts[sev] += 1

    audit_record = {
        "audit_id": audit_id,
        "contract_name": request.contract_name,
        "level": request.level,
        "score": result.get("score", 0.0),
        "secure": result.get("secure", False),
        "vulnerabilities": len(vulnerabilities),
    }
    _RECENT_AUDITS.append(audit_record)
    if len(_RECENT_AUDITS) > _MAX_RECENT:
        del _RECENT_AUDITS[: len(_RECENT_AUDITS) - _MAX_RECENT]

    _router_logger.log_info(
        f"Security audit complete: {len(vulnerabilities)} findings",
        "security_audit_complete",
        audit_id=audit_id,
        score=result.get("score", 0.0),
    )

    return SecurityAuditResponse(
        report=result.get("report") or {},
        vulnerabilities=[_to_vulnerability(v) for v in vulnerabilities],
        secure=bool(result.get("secure", False)),
        score=float(result.get("score", 0.0) or 0.0),
        level=request.level,
        passed=bool(result.get("secure", False)),
        total_vulnerabilities=len(vulnerabilities),
        critical_count=severity_counts["critical"],
        high_count=severity_counts["high"],
        medium_count=severity_counts["medium"],
        low_count=severity_counts["low"],
    )


@router.get("/reports", response_model=List[Dict[str, Any]])
async def list_recent_audits():
    """Retourne les derniers audits realises (les plus recents d'abord)."""
    return list(reversed(_RECENT_AUDITS))


__all__ = ["router"]