"""Tools `aprovar_regra` e `rejeitar_regra` — exigem token humano de uso único."""

from __future__ import annotations

from typing import Any

from ifabrica.config import Settings, get_settings
from ifabrica.errors import ErrorCode, IfabricaError
from ifabrica.storage.postgres import approve_proposal, connect, reject_proposal
from ifabrica.tools.common import require_writable


def aprovar_regra(
    *,
    proposal_id: str,
    approver: str,
    token: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Ativa a versão proposta; encerra a anterior com `valid_to` e status `superseded`."""
    settings = settings or get_settings()
    require_writable(settings)
    approver = (approver or "").strip()
    if not approver:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "approver é obrigatório")
    with connect(settings) as conn:
        return approve_proposal(conn, proposal_id=proposal_id, approver=approver, token=token)


def rejeitar_regra(
    *,
    proposal_id: str,
    approver: str,
    reason: str,
    token: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Rejeita a proposta; a versão fica `rejected` e nunca é recuperada."""
    settings = settings or get_settings()
    require_writable(settings)
    approver = (approver or "").strip()
    if not approver:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "approver é obrigatório")
    reason = (reason or "").strip()
    if not reason:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "reason é obrigatória")
    with connect(settings) as conn:
        return reject_proposal(conn, proposal_id=proposal_id, approver=approver, reason=reason, token=token)
