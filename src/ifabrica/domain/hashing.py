"""Hashing canônico (SHA-256) para proveniência de regras e manifestos."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    """Serialização JSON determinística (chaves ordenadas, sem espaços supérfluos)."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_content_hash(
    rule_code: str,
    domain: str,
    content: dict[str, Any],
    natural_language: str,
) -> str:
    """SHA-256 do conteúdo canônico de uma versão de regra."""
    payload = {
        "rule_code": rule_code,
        "domain": domain,
        "content": content,
        "natural_language": natural_language,
    }
    return sha256_hex(canonical_json(payload))


def query_hash(context: dict[str, Any]) -> str:
    """SHA-256 do contexto de uma consulta/validação."""
    return sha256_hex(canonical_json(context))
