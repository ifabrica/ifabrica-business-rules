"""Integração: recuperação temporal (as_of), filtro de domínio, híbrida e manifestos."""

from __future__ import annotations

from ifabrica.config import Settings
from ifabrica.retrieval.hybrid_search import hybrid_search, vector_literal
from ifabrica.retrieval.temporal_filter import TemporalFilter
from ifabrica.storage.postgres import connect
from ifabrica.tools.consultar import consultar_regras


def _rule(result: dict, code: str) -> dict:
    return next(rule for rule in result["rules"] if rule["code"] == code)


def test_consultar_returns_current_version_and_persists_manifest(seeded_db: Settings) -> None:
    result = consultar_regras(query="reembolso", settings=seeded_db)
    assert result["retrieval_mode"] == "lexical"
    assert result["embedding_unavailable"] is True
    assert result["manifest_persisted"] is True
    rule = _rule(result, "FIN-REFUND-001")
    assert rule["version"] == 3
    assert "R$ 500" in rule["natural_language"]
    assert len(rule["content_hash"]) == 64
    assert rule["content"]["severity"] == "high"

    with connect(seeded_db) as conn:
        manifest = conn.execute(
            "SELECT * FROM validation_manifests WHERE id = %s", (result["manifest_id"],)
        ).fetchone()
    assert manifest is not None
    assert manifest["decision"] == "PASS"
    assert manifest["context"]["embedding_unavailable"] is True
    assert manifest["context"]["retrieval_mode"] == "lexical"
    assert any(entry["code"] == "FIN-REFUND-001" for entry in manifest["rules_used"])


def test_as_of_returns_historical_version(seeded_db: Settings) -> None:
    june = consultar_regras(query="reembolso", as_of="2026-06-01T00:00:00Z", settings=seeded_db)
    assert _rule(june, "FIN-REFUND-001")["version"] == 2
    assert "R$ 300" in _rule(june, "FIN-REFUND-001")["natural_language"]

    early = consultar_regras(query="reembolso", as_of="2025-06-01T00:00:00Z", settings=seeded_db)
    assert _rule(early, "FIN-REFUND-001")["version"] == 1
    assert "R$ 100" in _rule(early, "FIN-REFUND-001")["natural_language"]

    before_all = consultar_regras(query="reembolso", as_of="2024-12-31", settings=seeded_db)
    assert before_all["rules"] == []


def test_temporal_boundary_is_strict_half_open(seeded_db: Settings) -> None:
    # v2 termina em 2026-10-01; v3 começa em 2026-10-01 → no instante exato vale v3.
    boundary = consultar_regras(query="reembolso", as_of="2026-10-01T00:00:00Z", settings=seeded_db)
    assert _rule(boundary, "FIN-REFUND-001")["version"] == 3
    just_before = consultar_regras(query="reembolso", as_of="2026-09-30T23:59:59Z", settings=seeded_db)
    assert _rule(just_before, "FIN-REFUND-001")["version"] == 2


def test_superseded_rule_versions_are_not_returned_outside_window(seeded_db: Settings) -> None:
    now = consultar_regras(query="desconto", settings=seeded_db)
    assert _rule(now, "DISC-MAX-001")["version"] == 2
    past = consultar_regras(query="desconto", as_of="2026-01-15", settings=seeded_db)
    assert _rule(past, "DISC-MAX-001")["version"] == 1


def test_domain_filter_applies_before_ranking(seeded_db: Settings) -> None:
    result = consultar_regras(query="frete grátis", domain="financeiro", settings=seeded_db)
    codes = {rule["code"] for rule in result["rules"]}
    assert "SHIP-FREE-001" not in codes
    assert all(rule["domain"] == "financeiro" for rule in result["rules"])


def test_dense_only_retrieval_and_hybrid_fusion(seeded_db: Settings) -> None:
    vec_a = [0.0] * 768
    vec_a[0] = 1.0
    vec_b = [0.0] * 768
    vec_b[1] = 1.0
    with connect(seeded_db) as conn:
        conn.execute(
            """
            UPDATE rule_versions rv SET embedding = %s::vector
            FROM business_rules r
            WHERE r.id = rv.rule_id AND r.code = 'SHIP-SLA-001'
            """,
            (vector_literal(vec_a),),
        )
        conn.execute(
            """
            UPDATE rule_versions rv SET embedding = %s::vector
            FROM business_rules r
            WHERE r.id = rv.rule_id AND r.code = 'STOCK-001'
            """,
            (vector_literal(vec_b),),
        )
        conn.commit()

        temporal = TemporalFilter.create()
        dense_only = hybrid_search(
            conn,
            query="zzzzzz",
            temporal=temporal,
            limit=3,
            candidates=10,
            query_embedding=vec_a,
        )
        assert [rule["code"] for rule in dense_only][:1] == ["SHIP-SLA-001"]

        fused = hybrid_search(
            conn,
            query="reembolso",
            temporal=temporal,
            limit=5,
            candidates=20,
            query_embedding=vec_a,
        )
        codes = [rule["code"] for rule in fused]
        assert "FIN-REFUND-001" in codes  # via lexical
        assert "SHIP-SLA-001" in codes  # via dense
        assert all(rule["score"] > 0 for rule in fused)

        # o pré-filtro temporal vale também para o ranking vetorial
        before = hybrid_search(
            conn,
            query="reembolso",
            temporal=TemporalFilter.create("2024-01-01"),
            limit=5,
            candidates=20,
            query_embedding=vec_a,
        )
        assert before == []


def test_empty_query_is_rejected(seeded_db: Settings) -> None:
    import pytest

    from ifabrica.errors import IfabricaError

    with pytest.raises(IfabricaError) as exc:
        consultar_regras(query="   ", settings=seeded_db)
    assert exc.value.code == "INVALID_CONTENT"
