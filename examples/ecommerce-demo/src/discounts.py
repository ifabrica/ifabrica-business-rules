"""Descontos — módulo fictício do projeto-exemplo (Loja Aurora)."""

from __future__ import annotations

from decimal import Decimal

MAX_DISCOUNT_PERCENT = Decimal("50")


def apply_discount(price: Decimal, percent: Decimal, director_approved: bool = False) -> Decimal:
    """Aplica desconto; acima de 50% exige aprovação da diretoria (DISC-MAX-001)."""
    if percent > MAX_DISCOUNT_PERCENT and not director_approved:
        raise ValueError("desconto acima de 50% exige aprovação da diretoria")
    return (price * (Decimal("100") - percent) / Decimal("100")).quantize(Decimal("0.01"))
