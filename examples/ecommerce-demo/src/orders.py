"""Pedidos — módulo fictício do projeto-exemplo (Loja Aurora)."""

from __future__ import annotations

import uuid

ORDER_STATUS_TOPIC = "orders.status-changed"


def change_status(order_id: str, new_status: str) -> dict:
    """Altera o status e publica o evento orders.status-changed (ORDER-001)."""
    event = {
        "event_id": str(uuid.uuid4()),
        "topic": ORDER_STATUS_TOPIC,
        "order_id": order_id,
        "status": new_status,
    }
    return {"order_id": order_id, "status": new_status, "event": event}
