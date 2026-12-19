"""Testes unitários do pré-filtro temporal e helpers de busca."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from ifabrica.errors import IfabricaError
from ifabrica.retrieval.hybrid_search import build_tsquery, vector_literal
from ifabrica.retrieval.temporal_filter import TemporalFilter, parse_as_of


def test_parse_as_of_none_is_now_utc() -> None:
    parsed = parse_as_of(None)
    assert parsed.tzinfo is not None
    assert abs((datetime.now(UTC) - parsed).total_seconds()) < 5


def test_parse_as_of_variants() -> None:
    assert parse_as_of("2026-06-01T00:00:00Z") == datetime(2026, 6, 1, tzinfo=UTC)
    assert parse_as_of("2026-06-01T03:00:00-03:00") == datetime(2026, 6, 1, 6, 0, tzinfo=UTC)
    assert parse_as_of("2026-06-01") == datetime(2026, 6, 1, tzinfo=UTC)
    naive = parse_as_of(datetime(2026, 6, 1, 12, 0))
    assert naive == datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def test_parse_as_of_invalid_raises_standard_code() -> None:
    with pytest.raises(IfabricaError) as exc:
        parse_as_of("ontem")
    assert exc.value.code == "INVALID_CONTENT"


def test_temporal_filter_where_contains_hard_window() -> None:
    flt = TemporalFilter.create("2026-06-01", ["financeiro", "frete"])
    sql, params = flt.where()
    assert "rv.status IN ('active','superseded')" in sql
    assert "rv.valid_from <= %(as_of)s" in sql
    assert "rv.valid_to IS NULL OR %(as_of)s < rv.valid_to" in sql
    assert "r.domain = ANY(%(domains)s)" in sql
    assert params["as_of"] == datetime(2026, 6, 1, tzinfo=UTC)
    assert params["domains"] == ["financeiro", "frete"]


def test_temporal_filter_without_domain() -> None:
    sql, params = TemporalFilter.create().where()
    assert "domains" not in params
    assert "ANY" not in sql


def test_build_tsquery_ors_terms_and_strips_punctuation() -> None:
    assert build_tsquery("reembolso acima de R$ 500") == "'reembolso' | 'acima' | 'de' | 'R' | '500'"
    assert build_tsquery("o'neill; DROP TABLE") == "'o' | 'neill' | 'DROP' | 'TABLE'"
    assert build_tsquery("!!!") is None
    assert build_tsquery("") is None


def test_vector_literal() -> None:
    assert vector_literal([0.5, 1, -0.25]) == "[0.5,1,-0.25]"
