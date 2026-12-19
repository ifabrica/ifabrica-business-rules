"""Frete — módulo fictício do projeto-exemplo (Loja Aurora)."""

from __future__ import annotations

from decimal import Decimal

FREE_SHIPPING_THRESHOLD = Decimal("299")
MAX_DELIVERY_BUSINESS_DAYS = 7
LATE_DELIVERY_COUPON_PERCENT = 10


def shipping_cost(cart_total: Decimal) -> Decimal:
    """Frete grátis apenas acima de R$ 299 (SHIP-FREE-001)."""
    if cart_total > FREE_SHIPPING_THRESHOLD:
        return Decimal("0")
    return Decimal("19.90")
