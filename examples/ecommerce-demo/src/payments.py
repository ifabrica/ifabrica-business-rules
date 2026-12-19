"""Pagamentos — módulo fictício do projeto-exemplo (Loja Aurora)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Payment:
    method: str  # "pix" | "credit_card"
    status: str
    psp_reference: str | None = None


def confirm_payment(payment: Payment) -> Payment:
    """Pix só é confirmado após liquidação do PSP (PAY-PIX-001). Cartões são tokenizados (PAY-CARD-001)."""
    if payment.method == "pix" and not payment.psp_reference:
        return payment
    payment.status = "confirmed"
    return payment
