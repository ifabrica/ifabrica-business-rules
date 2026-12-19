"""Checkout — módulo fictício do projeto-exemplo (Loja Aurora)."""

from __future__ import annotations

from decimal import Decimal

from discounts import apply_discount
from shipping import shipping_cost


def total(cart_total: Decimal, discount_percent: Decimal = Decimal("0")) -> Decimal:
    """Total do pedido: subtotal com desconto + frete."""
    discounted = apply_discount(cart_total, discount_percent)
    return discounted + shipping_cost(cart_total)
