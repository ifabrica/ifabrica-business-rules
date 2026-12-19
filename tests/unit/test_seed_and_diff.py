"""Testes unitários do diff estruturado, do loader de seed e do gate."""

from __future__ import annotations

from pathlib import Path

import pytest

from ifabrica.domain.models import validate_rule_content
from ifabrica.errors import IfabricaError
from ifabrica.storage.seed import load_seed_rules
from ifabrica.tools.diff import structured_diff

REPO_ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = REPO_ROOT / "examples" / "ecommerce-demo" / "rules"


def test_all_example_rules_validate_against_schema() -> None:
    files = sorted(RULES_DIR.glob("*.yaml"))
    assert len(files) == 15
    rules = load_seed_rules(RULES_DIR)
    assert len(rules) == 15
    domains = {rule.domain for rule in rules}
    assert {
        "financeiro",
        "frete",
        "desconto",
        "cancelamento",
        "devolucao",
        "pagamento",
        "privacidade",
        "estoque",
        "pedidos",
    } <= domains
    for rule in rules:
        for version in rule.versions:
            validate_rule_content(version.content)
            assert version.content_hash
            assert len(version.content_hash) == 64


def test_multi_version_rules_have_single_active_version() -> None:
    rules = {rule.rule_code: rule for rule in load_seed_rules(RULES_DIR)}
    refund = rules["FIN-REFUND-001"]
    assert [v.version for v in refund.versions] == [1, 2, 3]
    assert [v.valid_to is None for v in refund.versions] == [False, False, True]


def test_seed_rejects_overlapping_windows(tmp_path: Path) -> None:
    (tmp_path / "X.yaml").write_text(
        """
rule_code: X-TEST-001
domain: teste
versions:
  - version: 1
    valid_from: "2026-01-01T00:00:00Z"
    valid_to: "2026-06-01T00:00:00Z"
    natural_language: "a"
    content:
      severity: low
      condition: {description_any: [a]}
      action: {forbids_any: [b]}
  - version: 2
    valid_from: "2026-05-01T00:00:00Z"
    valid_to: null
    natural_language: "b"
    content:
      severity: low
      condition: {description_any: [a]}
      action: {forbids_any: [b]}
""",
        encoding="utf-8",
    )
    with pytest.raises(IfabricaError) as exc:
        load_seed_rules(tmp_path)
    assert exc.value.code == "INVALID_CONTENT"


def test_structured_diff_reports_nested_fields() -> None:
    old = {
        "natural_language": "a",
        "content": {"action": {"forbids_any": ["x"], "message": "m"}, "severity": "low"},
    }
    new = {
        "natural_language": "b",
        "content": {"action": {"forbids_any": ["x", "y"], "message": "m"}, "severity": "high"},
    }
    changes = structured_diff(old, new)
    by_field = {change["field"]: change for change in changes}
    assert by_field["natural_language"] == {"field": "natural_language", "from": "a", "to": "b"}
    assert by_field["content.severity"] == {"field": "content.severity", "from": "low", "to": "high"}
    assert by_field["content.action.forbids_any"]["to"] == ["x", "y"]
    assert "content.action.message" not in by_field
