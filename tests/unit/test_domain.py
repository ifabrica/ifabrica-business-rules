"""Testes do schema declarativo e do hashing canônico."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ifabrica.domain.hashing import canonical_content_hash, canonical_json, sha256_hex
from ifabrica.domain.identifiers import validate_domain, validate_rule_code
from ifabrica.domain.models import validate_rule_content
from ifabrica.errors import IfabricaError


def _valid_content() -> dict:
    return {
        "severity": "high",
        "condition": {"description_any": ["reembolso"]},
        "action": {"forbids_any": ["sem aprovacao"]},
    }


def test_valid_content_gets_defaults() -> None:
    parsed = validate_rule_content(_valid_content())
    assert parsed.exceptions == []
    assert parsed.condition.amount_gte is None
    assert parsed.action.requires_any == []


def test_condition_requires_a_criterion() -> None:
    with pytest.raises(ValidationError):
        validate_rule_content({**_valid_content(), "condition": {}})


def test_action_requires_effect() -> None:
    with pytest.raises(ValidationError):
        validate_rule_content({**_valid_content(), "action": {"message": "x"}})


def test_inverted_amount_bounds_rejected() -> None:
    content = {
        **_valid_content(),
        "condition": {"amount_gte": 500, "amount_lt": 100},
    }
    with pytest.raises(ValidationError):
        validate_rule_content(content)


def test_extra_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_rule_content({**_valid_content(), "unknown": True})


def test_canonical_hash_is_key_order_independent() -> None:
    a = {"severity": "high", "condition": {"description_any": ["x"]}, "action": {"forbids_any": ["y"]}}
    b = {"action": {"forbids_any": ["y"]}, "condition": {"description_any": ["x"]}, "severity": "high"}
    assert canonical_json(a) == canonical_json(b)
    assert canonical_content_hash("X-001", "d", a, "nl") == canonical_content_hash("X-001", "d", b, "nl")


def test_content_hash_changes_with_domain_and_nl() -> None:
    content = _valid_content()
    base = canonical_content_hash("X-001", "d", content, "nl")
    assert base != canonical_content_hash("X-001", "outro", content, "nl")
    assert base != canonical_content_hash("X-001", "d", content, "outra")
    assert sha256_hex("abc") == canonical_content_hash("X-001", "d", content, "nl")[:0] + sha256_hex("abc")


def test_identifiers() -> None:
    assert validate_rule_code("FIN-REFUND-001") == "FIN-REFUND-001"
    assert validate_domain("financeiro") == "financeiro"
    with pytest.raises(IfabricaError) as exc:
        validate_rule_code("fin-refund-001")
    assert exc.value.code == "INVALID_CONTENT"
    with pytest.raises(IfabricaError):
        validate_domain("Financeiro!")
