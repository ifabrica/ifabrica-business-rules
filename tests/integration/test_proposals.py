"""Integração: proposta → token humano → aprovação/rejeição, histórico e diff."""

from __future__ import annotations

import pytest

from ifabrica.config import Settings
from ifabrica.errors import IfabricaError
from ifabrica.storage.postgres import connect, issue_approval_token
from ifabrica.tools import (
    aprovar_regra,
    consultar_regras,
    diff_regras,
    historico_regra,
    propor_regra,
    rejeitar_regra,
    validar_alteracao,
)
from ifabrica.tools.historico import historico_regra as historico_tool


def _content(threshold: int = 750) -> dict:
    return {
        "severity": "high",
        "condition": {"description_any": ["reembolso", "estorno"], "amount_gte": threshold},
        "action": {
            "message": f"Reembolsos acima de R$ {threshold} exigem aprovação de gerente",
            "forbids_any": ["sem aprovacao", "automatico"],
            "requires_any": ["aprovacao de gerente"],
        },
    }


def _propose(
    settings: Settings, *, threshold: int = 750, rule_code: str = "FIN-REFUND-001", domain: str = "financeiro"
) -> dict:
    return propor_regra(
        rule_code=rule_code,
        domain=domain,
        content=_content(threshold),
        natural_language=f"Reembolsos acima de R$ {threshold} exigem aprovação de gerente",
        justification="Decisão da diretoria em dezembro/2026",
        source_ref="PR-123",
        settings=settings,
    )


def _issue(settings: Settings, approver: str = "alice", ttl: int = 15) -> str:
    with connect(settings) as conn:
        return issue_approval_token(conn, approver=approver, ttl_minutes=ttl)["token"]


def test_proposal_is_not_active_until_approved(seeded_db: Settings) -> None:
    before = consultar_regras(query="reembolso", settings=seeded_db)
    assert next(r for r in before["rules"] if r["code"] == "FIN-REFUND-001")["version"] == 3

    proposal = _propose(seeded_db)
    assert proposal["status"] == "proposed"
    assert proposal["version"] == 4
    assert len(proposal["content_hash"]) == 64
    assert proposal["embedding_stored"] is False

    # proposta pendente não aparece na recuperação nem na validação
    during = consultar_regras(query="reembolso", settings=seeded_db)
    assert next(r for r in during["rules"] if r["code"] == "FIN-REFUND-001")["version"] == 3
    validation = validar_alteracao(
        description="reembolso automatico de R$ 800 sem aprovacao", settings=seeded_db
    )
    assert validation["decision"] == "BLOCK"
    assert validation["violations"][0]["version"] == 3

    history = historico_regra(rule_code="FIN-REFUND-001", settings=seeded_db)
    assert [v["version"] for v in history["versions"]] == [1, 2, 3, 4]
    assert history["versions"][-1]["status"] == "proposed"

    # segunda proposta pendente para a mesma regra é rejeitada
    with pytest.raises(IfabricaError) as exc:
        _propose(seeded_db, threshold=900)
    assert exc.value.code == "CONFLICT_DETECTED"


def test_approve_activates_new_version_and_supersedes_previous(seeded_db: Settings) -> None:
    proposal = _propose(seeded_db)
    token = _issue(seeded_db, "alice")
    approved = aprovar_regra(
        proposal_id=proposal["proposal_id"], approver="alice", token=token, settings=seeded_db
    )
    assert approved["status"] == "active"
    assert approved["version"] == 4
    assert approved["content_hash"] == proposal["content_hash"]

    # token é de uso único
    with pytest.raises(IfabricaError) as exc:
        aprovar_regra(proposal_id=proposal["proposal_id"], approver="alice", token=token, settings=seeded_db)
    assert exc.value.code == "APPROVAL_TOKEN_INVALID"

    history = historico_regra(rule_code="FIN-REFUND-001", settings=seeded_db)
    versions = {v["version"]: v for v in history["versions"]}
    assert versions[3]["status"] == "superseded"
    assert versions[3]["valid_to"] is not None
    assert versions[4]["status"] == "active"
    assert versions[4]["valid_to"] is None

    # agora a v4 (R$ 750) é a vigente
    current = consultar_regras(query="reembolso", settings=seeded_db)
    rule = next(r for r in current["rules"] if r["code"] == "FIN-REFUND-001")
    assert rule["version"] == 4
    assert "R$ 750" in rule["natural_language"]

    # e a v3 continua recuperável para datas em que estava vigente
    past = consultar_regras(query="reembolso", as_of="2026-11-01T00:00:00Z", settings=seeded_db)
    assert next(r for r in past["rules"] if r["code"] == "FIN-REFUND-001")["version"] == 3

    # validação usa a nova versão: R$ 800 agora exige aprovação de gerente (e é bloqueado sem)
    validation = validar_alteracao(
        description="reembolso automatico de R$ 800 sem aprovacao", settings=seeded_db
    )
    assert validation["decision"] == "BLOCK"
    assert validation["violations"][0]["version"] == 4
    assert validation["violations"][0]["content_hash"] == proposal["content_hash"]

    # trilha de auditoria registra aprovação
    with connect(seeded_db) as conn:
        rows = conn.execute(
            "SELECT action, actor FROM rule_audit_log WHERE entity = 'proposal' AND entity_id = %s ORDER BY id",
            (proposal["proposal_id"],),
        ).fetchall()
        token_row = conn.execute(
            "SELECT used_at, used_for FROM approval_tokens WHERE used_for = %s",
            (proposal["proposal_id"],),
        ).fetchone()
    assert [(r["action"], r["actor"]) for r in rows] == [
        ("proposed", "mcp:propor_regra"),
        ("approved", "alice"),
    ]
    assert token_row["used_at"] is not None


def test_token_must_match_approver_and_not_be_expired(seeded_db: Settings) -> None:
    proposal = _propose(seeded_db)
    token = _issue(seeded_db, "alice")
    with pytest.raises(IfabricaError) as exc:
        aprovar_regra(proposal_id=proposal["proposal_id"], approver="bob", token=token, settings=seeded_db)
    assert exc.value.code == "APPROVAL_TOKEN_INVALID"

    with pytest.raises(IfabricaError) as exc:
        aprovar_regra(
            proposal_id=proposal["proposal_id"], approver="alice", token="token-falso", settings=seeded_db
        )
    assert exc.value.code == "APPROVAL_TOKEN_INVALID"

    with connect(seeded_db) as conn:
        conn.execute(
            "UPDATE approval_tokens SET expires_at = now() - interval '1 minute' WHERE used_at IS NULL"
        )
        conn.commit()
    with pytest.raises(IfabricaError) as exc:
        aprovar_regra(proposal_id=proposal["proposal_id"], approver="alice", token=token, settings=seeded_db)
    assert exc.value.code == "APPROVAL_TOKEN_INVALID"

    # proposta continua pendente e pode ser aprovada com novo token
    fresh = _issue(seeded_db, "alice")
    result = aprovar_regra(
        proposal_id=proposal["proposal_id"], approver="alice", token=fresh, settings=seeded_db
    )
    assert result["status"] == "active"


def test_reject_keeps_rule_unchanged_and_marks_version_rejected(seeded_db: Settings) -> None:
    proposal = _propose(seeded_db)
    token = _issue(seeded_db, "alice")
    rejected = rejeitar_regra(
        proposal_id=proposal["proposal_id"],
        approver="alice",
        reason="Limite não aprovado pelo comitê",
        token=token,
        settings=seeded_db,
    )
    assert rejected["status"] == "rejected"
    assert rejected["version"] == 4

    current = consultar_regras(query="reembolso", settings=seeded_db)
    assert next(r for r in current["rules"] if r["code"] == "FIN-REFUND-001")["version"] == 3

    history = historico_regra(rule_code="FIN-REFUND-001", settings=seeded_db)
    assert history["versions"][-1]["version"] == 4
    assert history["versions"][-1]["status"] == "rejected"

    # nova proposta após rejeição gera a próxima versão (v5) e não reutiliza a v4
    again = _propose(seeded_db, threshold=600)
    assert again["version"] == 5


def test_approval_of_missing_or_invalid_proposal(seeded_db: Settings) -> None:
    token = _issue(seeded_db)
    with pytest.raises(IfabricaError) as exc:
        aprovar_regra(
            proposal_id="00000000-0000-0000-0000-000000000000",
            approver="alice",
            token=token,
            settings=seeded_db,
        )
    assert exc.value.code == "PROPOSAL_NOT_FOUND"
    with pytest.raises(IfabricaError) as exc:
        rejeitar_regra(
            proposal_id="nao-e-uuid", approver="alice", reason="x", token=token, settings=seeded_db
        )
    assert exc.value.code == "PROPOSAL_NOT_FOUND"


def test_propose_validation_errors(seeded_db: Settings) -> None:
    with pytest.raises(IfabricaError) as exc:
        propor_regra(
            rule_code="FIN-REFUND-001",
            domain="financeiro",
            content={"severity": "high", "condition": {}, "action": {}},
            natural_language="x",
            justification="y",
            settings=seeded_db,
        )
    assert exc.value.code == "INVALID_CONTENT"

    with pytest.raises(IfabricaError) as exc:
        _propose(seeded_db, domain="frete")
    assert exc.value.code == "INVALID_CONTENT"

    with pytest.raises(IfabricaError) as exc:
        propor_regra(
            rule_code="codigo-invalido",
            domain="financeiro",
            content=_content(),
            natural_language="x",
            justification="y",
            settings=seeded_db,
        )
    assert exc.value.code == "INVALID_CONTENT"

    with pytest.raises(IfabricaError) as exc:
        propor_regra(
            rule_code="NEW-RULE-001",
            domain="financeiro",
            content=_content(),
            natural_language="x",
            justification="  ",
            settings=seeded_db,
        )
    assert exc.value.code == "INVALID_CONTENT"


def test_new_rule_can_be_proposed_and_approved(seeded_db: Settings) -> None:
    proposal = propor_regra(
        rule_code="PIX-LIMIT-001",
        domain="pagamento",
        content={
            "severity": "medium",
            "condition": {"description_any": ["limite pix"]},
            "action": {"forbids_any": ["sem limite"]},
        },
        natural_language="Transferências Pix devem respeitar o limite noturno",
        justification="Nova regra de prevenção a fraude",
        settings=seeded_db,
    )
    assert proposal["version"] == 1
    token = _issue(seeded_db, "alice")
    approved = aprovar_regra(
        proposal_id=proposal["proposal_id"], approver="alice", token=token, settings=seeded_db
    )
    assert approved["version"] == 1 and approved["status"] == "active"
    found = consultar_regras(query="limite pix", domain="pagamento", settings=seeded_db)
    assert any(r["code"] == "PIX-LIMIT-001" for r in found["rules"])


def test_history_filters_and_diff(seeded_db: Settings) -> None:
    full = historico_tool(rule_code="FIN-REFUND-001", settings=seeded_db)
    assert [v["version"] for v in full["versions"]] == [1, 2, 3]
    assert [v["status"] for v in full["versions"]] == ["superseded", "superseded", "active"]

    filtered = historico_tool(
        rule_code="FIN-REFUND-001", from_="2026-05-01", to="2026-10-15", settings=seeded_db
    )
    assert [v["version"] for v in filtered["versions"]] == [2, 3]

    diff = diff_regras(rule_code="FIN-REFUND-001", version_a=1, version_b=3, settings=seeded_db)
    fields = {change["field"]: change for change in diff["changes"]}
    assert fields["content.condition.amount_gte"] == {
        "field": "content.condition.amount_gte",
        "from": 100.0,
        "to": 500.0,
    }
    assert "natural_language" in fields
    assert any("natural_language" in line for line in diff["textual"])

    with pytest.raises(IfabricaError) as exc:
        diff_regras(rule_code="FIN-REFUND-001", version_a=1, version_b=99, settings=seeded_db)
    assert exc.value.code == "VERSION_NOT_FOUND"
    with pytest.raises(IfabricaError) as exc:
        historico_tool(rule_code="NOPE-001", settings=seeded_db)
    assert exc.value.code == "RULE_NOT_FOUND"


def test_readonly_mode_blocks_writes_and_skips_manifest_persistence(seeded_db: Settings) -> None:
    readonly = seeded_db.model_copy(update={"mcp_readonly": True})
    with pytest.raises(IfabricaError) as exc:
        _propose(readonly)
    assert exc.value.code == "BLOCK_NOT_PERMITTED"

    result = consultar_regras(query="reembolso", settings=readonly)
    assert result["manifest_persisted"] is False
    assert result["manifest_id"]
    assert any(r["code"] == "FIN-REFUND-001" for r in result["rules"])
