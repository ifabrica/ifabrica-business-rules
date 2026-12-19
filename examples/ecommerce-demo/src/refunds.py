"""Reembolsos — módulo fictício do projeto-exemplo (Loja Aurora)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

REFUND_APPROVAL_THRESHOLD = Decimal("500")


@dataclass
class RefundRequest:
    order_id: str
    amount: Decimal
    reason: str
    manager_approved: bool = False


def request_refund(request: RefundRequest) -> dict:
    """Solicita reembolso; acima do limite exige aprovação de gerente (FIN-REFUND-001)."""
    if request.amount > REFUND_APPROVAL_THRESHOLD and not request.manager_approved:
        return {"status": "pending_manager_approval", "order_id": request.order_id}
    return {"status": "refunded", "order_id": request.order_id, "amount": str(request.amount)}
