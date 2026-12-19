"""Gravação de manifestos de decisão em `validation_manifests`."""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from ifabrica.domain.hashing import query_hash


class ManifestRecorder:
    """Persiste `{query_hash, context, rules_used, decision}` e devolve o id do manifesto."""

    def __init__(self, conn: Any) -> None:
        self.conn = conn

    def record(self, *, context: dict[str, Any], rules_used: list[dict[str, Any]], decision: str) -> str:
        return record_manifest(self.conn, context=context, rules_used=rules_used, decision=decision)


def rules_used_entries(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reduz regras ao conjunto de proveniência registrado no manifesto."""
    entries: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for rule in rules:
        code = rule.get("rule_code") or rule["code"]
        key = (code, int(rule["version"]))
        if key in seen:
            continue
        seen.add(key)
        entries.append(
            {
                "code": code,
                "version": int(rule["version"]),
                "content_hash": rule["content_hash"],
            }
        )
    return entries


def record_manifest(
    conn: Any,
    *,
    context: dict[str, Any],
    rules_used: list[dict[str, Any]],
    decision: str,
) -> str:
    row = conn.execute(
        """
        INSERT INTO validation_manifests (query_hash, context, rules_used, decision)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (query_hash(context), Jsonb(context), Jsonb(rules_used), decision),
    ).fetchone()
    return str(row["id"])
