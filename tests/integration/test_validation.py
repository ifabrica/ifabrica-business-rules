"""Integração: validar_alteracao (PASS/WARN/BLOCK), fail-closed e manifestos."""

from __future__ import annotations

from ifabrica.config import Settings
from ifabrica.storage.postgres import connect
from ifabrica.tools.validar import validar_alteracao


def test_violation_blocks_and_cites_version_hash_manifest(seeded_db: Settings) -> None:
    result = validar_alteracao(
        description="implementar reembolso automatico de R$ 800 sem aprovacao de gerente",
        affected_files=["src/refunds.py"],
        settings=seeded_db,
    )
    assert result["decision"] == "BLOCK"
    assert result["violations"], "deveria citar a regra violada"
    violation = result["violations"][0]
    assert violation["rule_code"] == "FIN-REFUND-001"
    assert violation["version"] == 3
    assert violation["severity"] == "high"
    assert violation["confidence"] >= 0.75
    assert len(violation["content_hash"]) == 64
    assert "Reembolsos acima de R$ 500" in violation["natural_language"]

    manifest_id = result["manifest_id"]
    assert manifest_id
    with connect(seeded_db) as conn:
        manifest = conn.execute("SELECT * FROM validation_manifests WHERE id = %s", (manifest_id,)).fetchone()
        audit = conn.execute(
            "SELECT * FROM rule_audit_log WHERE entity = 'manifest' AND entity_id = %s",
            (manifest_id,),
        ).fetchone()
    assert manifest["decision"] == "BLOCK"
    entry = manifest["rules_used"][0]
    assert entry["code"] == violation["rule_code"]
    assert entry["version"] == 3
    assert entry["content_hash"] == violation["content_hash"]
    assert manifest["context"]["description"].startswith("implementar reembolso")
    assert manifest["context"]["embedding_unavailable"] is True
    assert len(manifest["query_hash"]) == 64
    assert audit is not None and audit["action"] == "block"


def test_compliant_change_passes(seeded_db: Settings) -> None:
    result = validar_alteracao(
        description="reembolso de R$ 800 com aprovacao de gerente",
        affected_files=["src/refunds.py"],
        settings=seeded_db,
    )
    assert result["decision"] == "PASS"
    assert result["violations"] == []
    assert result["warnings"] == []
    assert result["evaluated_rules"] >= 1
    with connect(seeded_db) as conn:
        manifest = conn.execute(
            "SELECT decision FROM validation_manifests WHERE id = %s", (result["manifest_id"],)
        ).fetchone()
    assert manifest["decision"] == "PASS"


def test_below_amount_threshold_does_not_trigger(seeded_db: Settings) -> None:
    result = validar_alteracao(
        description="reembolso automatico de R$ 300 sem aprovacao",
        settings=seeded_db,
    )
    assert result["decision"] == "PASS"


def test_medium_severity_rule_warns(seeded_db: Settings) -> None:
    result = validar_alteracao(
        description="reembolso parcial sem o frete para o cliente",
        settings=seeded_db,
    )
    assert result["decision"] == "WARN"
    assert result["violations"] == []
    warning = next(w for w in result["warnings"] if w["rule_code"] == "FIN-REFUND-002")
    assert warning["severity"] == "medium"
    with connect(seeded_db) as conn:
        manifest = conn.execute(
            "SELECT decision FROM validation_manifests WHERE id = %s", (result["manifest_id"],)
        ).fetchone()
    assert manifest["decision"] == "WARN"


def test_as_of_uses_rule_version_valid_at_that_time(seeded_db: Settings) -> None:
    past = validar_alteracao(
        description="reembolso automatico de R$ 400 sem aprovacao",
        as_of="2026-06-01T00:00:00Z",
        settings=seeded_db,
    )
    assert past["decision"] == "BLOCK"
    assert past["violations"][0]["rule_code"] == "FIN-REFUND-001"
    assert past["violations"][0]["version"] == 2

    now = validar_alteracao(
        description="reembolso automatico de R$ 400 sem aprovacao",
        settings=seeded_db,
    )
    assert now["decision"] == "PASS"


def test_domain_filter_restricts_evaluated_rules(seeded_db: Settings) -> None:
    result = validar_alteracao(
        description="reembolso automatico de R$ 800 sem aprovacao",
        domain="frete",
        settings=seeded_db,
    )
    assert result["decision"] == "PASS"


def test_several_rules_can_trigger(seeded_db: Settings) -> None:
    result = validar_alteracao(
        description="reembolso de R$ 800 sem aprovacao e desconto de 70% para todos",
        settings=seeded_db,
    )
    codes = {entry["rule_code"] for entry in result["violations"]}
    assert {"FIN-REFUND-001", "DISC-MAX-001"} <= codes
    assert result["decision"] == "BLOCK"


def test_database_unavailable_fails_closed() -> None:
    broken = Settings(
        database_url="postgresql://ifabrica:ifabrica@127.0.0.1:5999/ifabrica",
        db_connect_timeout=1,
        embedding_provider="disabled",
    )
    result = validar_alteracao(description="reembolso de R$ 800", settings=broken)
    assert result["decision"] == "BLOCK"
    assert result["manifest_id"] is None
    assert result["errors"][0]["code"] == "DB_UNAVAILABLE"


def test_low_confidence_blocks_are_downgraded_to_warn(seeded_db: Settings) -> None:
    strict = seeded_db.model_copy(update={"min_confidence": 0.99})
    result = validar_alteracao(
        description="reembolso automatico de R$ 800 sem aprovacao",
        settings=strict,
    )
    assert result["decision"] == "WARN"
    assert result["violations"] == []
    entry = next(w for w in result["warnings"] if w["rule_code"] == "FIN-REFUND-001")
    assert entry["severity_downgraded"] is True


def test_empty_description_is_invalid(seeded_db: Settings) -> None:
    import pytest

    from ifabrica.errors import IfabricaError

    with pytest.raises(IfabricaError) as exc:
        validar_alteracao(description="  ", settings=seeded_db)
    assert exc.value.code == "INVALID_CONTENT"
