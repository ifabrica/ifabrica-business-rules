"""Testes unitários do motor determinístico."""

from __future__ import annotations

from ifabrica.domain.matcher import (
    evaluate_rule,
    extract_amount,
    extract_percent,
    glob_match,
    normalize,
)

FIN_REFUND = {
    "severity": "high",
    "condition": {"description_any": ["reembolso", "estorno"], "amount_gte": 500},
    "action": {
        "forbids_any": ["sem aprovacao", "automatico"],
        "requires_any": ["aprovacao de gerente", "manager approval"],
    },
    "exceptions": [
        {"description_any": ["reembolso de cortesia"]},
    ],
}


def _eval(description: str, content=None, files=None):
    return evaluate_rule(
        rule_code="FIN-REFUND-001",
        version=3,
        content_hash="abc123",
        content=content or FIN_REFUND,
        natural_language="Reembolsos acima de R$ 500 exigem aprovação de gerente",
        description=description,
        affected_files=files or [],
    )


def test_normalize_removes_accents_and_case() -> None:
    assert normalize("  Reembôlso   AUTOMÁTICO ") == "reembolso automatico"


def test_extract_amount_and_percent() -> None:
    assert extract_amount("reembolso de R$ 1.234,56 ou R$ 800") == 1234.56
    assert extract_amount("sem valor") is None
    assert extract_percent("desconto de 70% e 12,5%") == 70.0
    assert extract_percent("sem percentual") is None


def test_glob_match_double_star() -> None:
    assert glob_match("src/refunds/service.py", "src/refunds/**")
    assert glob_match("src/refunds/2026/service.py", "src/refunds/**")
    assert glob_match("src/refunds.py", "src/refunds.py")
    assert not glob_match("src/shipping.py", "src/refunds/**")
    assert glob_match("src/a/b/c.py", "src/**/c.py")


def test_block_when_forbidden_term_present() -> None:
    violation = _eval("implementar reembolso automatico de R$ 800")
    assert violation is not None
    assert violation.decision == "BLOCK"
    assert violation.confidence >= 0.75
    assert "proibida" in violation.reason
    assert violation.content_hash == "abc123"
    assert violation.version == 3


def test_block_when_required_control_missing() -> None:
    violation = _eval("reembolso de R$ 700 para o cliente")
    assert violation is not None
    assert violation.decision == "BLOCK"
    assert "controle obrigatório ausente" in violation.reason


def test_no_violation_when_required_control_present() -> None:
    assert _eval("reembolso de R$ 700 com aprovacao de gerente") is None


def test_no_violation_below_amount_threshold() -> None:
    assert _eval("reembolso automatico de R$ 300 sem aprovacao") is None


def test_no_violation_without_trigger_keyword() -> None:
    assert _eval("ajuste no cálculo de frete internacional de R$ 900") is None


def test_exception_suppresses_rule() -> None:
    assert _eval("reembolso de cortesia de R$ 900 sem aprovacao") is None


def test_medium_severity_maps_to_warn() -> None:
    content = {
        "severity": "medium",
        "condition": {"description_any": ["reembolso parcial"]},
        "action": {"forbids_any": ["sem o frete"]},
    }
    violation = _eval("reembolso parcial sem o frete", content)
    assert violation is not None
    assert violation.decision == "WARN"


def test_percent_condition_and_requires() -> None:
    content = {
        "severity": "high",
        "condition": {"description_any": ["desconto"], "percent_gte": 50},
        "action": {"requires_any": ["diretoria"]},
    }
    assert _eval("desconto de 30% para todos", content) is None
    blocked = _eval("desconto de 70% para todos", content)
    assert blocked is not None and blocked.decision == "BLOCK"
    assert _eval("desconto de 70% com aprovacao da diretoria", content) is None


def test_files_any_condition() -> None:
    content = {
        "severity": "high",
        "condition": {"files_any": ["src/refunds/**"], "description_any": ["reembolso"]},
        "action": {"forbids_any": ["sem aprovacao"]},
    }
    assert _eval("reembolso sem aprovacao", content, files=["src/shipping.py"]) is None
    assert _eval("reembolso sem aprovacao", content, files=["src/refunds/api.py"]) is not None


def test_invalid_rule_content_warns_instead_of_crashing() -> None:
    violation = _eval("qualquer coisa", {"severity": "high", "condition": {}})
    assert violation is not None
    assert violation.decision == "WARN"
    assert "inválido" in violation.reason


def test_description_all_requires_every_term() -> None:
    content = {
        "severity": "medium",
        "condition": {"description_any": ["cupom"], "description_all": ["frete gratis"]},
        "action": {"forbids_any": ["cumular"]},
    }
    assert _eval("cumular cupom com frete gratis", content) is not None
    assert _eval("cumular cupom com frete expresso", content) is None
