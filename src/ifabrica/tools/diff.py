"""Tool `diff_regras` — diff estruturado entre duas versões."""

from __future__ import annotations

from typing import Any

from ifabrica.config import Settings, get_settings
from ifabrica.errors import ErrorCode, IfabricaError
from ifabrica.storage.postgres import connect, fetch_rule_version


def structured_diff(old: Any, new: Any, prefix: str = "") -> list[dict[str, Any]]:
    """Compara dois documentos JSON e devolve mudanças por caminho (`campo`)."""
    changes: list[dict[str, Any]] = []
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(set(old) | set(new)):
            path = f"{prefix}.{key}" if prefix else str(key)
            changes.extend(structured_diff(old.get(key), new.get(key), path))
        return changes
    if old != new:
        changes.append({"field": prefix or "$", "from": old, "to": new})
    return changes


def _format_change(change: dict[str, Any]) -> str:
    return f"{change['field']}: {change['from']!r} → {change['to']!r}"


def diff_regras(
    *,
    rule_code: str,
    version_a: int,
    version_b: int,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    code = (rule_code or "").strip()
    with connect(settings, readonly=True) as conn:
        a = fetch_rule_version(conn, code, int(version_a))
        b = fetch_rule_version(conn, code, int(version_b))
    if a is None:
        raise IfabricaError(ErrorCode.VERSION_NOT_FOUND, f"{rule_code} v{version_a} não encontrada")
    if b is None:
        raise IfabricaError(ErrorCode.VERSION_NOT_FOUND, f"{rule_code} v{version_b} não encontrada")
    doc_a = {"natural_language": a["natural_language"], "content": a["content"]}
    doc_b = {"natural_language": b["natural_language"], "content": b["content"]}
    changes = structured_diff(doc_a, doc_b)
    return {
        "rule_code": code,
        "version_a": int(version_a),
        "version_b": int(version_b),
        "changes": changes,
        "textual": [_format_change(change) for change in changes],
    }
