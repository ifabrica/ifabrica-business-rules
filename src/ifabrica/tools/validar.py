"""Tool `validar_alteracao` — gate determinístico com manifesto e falha fechada."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ifabrica.config import Settings, get_settings
from ifabrica.domain.hashing import query_hash
from ifabrica.domain.matcher import Violation, evaluate_rule
from ifabrica.errors import ErrorCode, IfabricaError
from ifabrica.manifest.recorder import record_manifest, rules_used_entries
from ifabrica.retrieval.hybrid_search import hybrid_search
from ifabrica.retrieval.reranker import rerank_rules
from ifabrica.retrieval.temporal_filter import TemporalFilter
from ifabrica.storage.postgres import connect, insert_audit
from ifabrica.tools.common import try_query_embedding


def _valid_from(rule: dict[str, Any]) -> datetime | None:
    raw = rule.get("valid_from")
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def validar_alteracao(
    *,
    description: str,
    affected_files: list[str] | None = None,
    domain: str | None = None,
    as_of: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Valida uma alteração contra as regras vigentes; nunca levanta erro quando o banco cai."""
    settings = settings or get_settings()
    description = (description or "").strip()
    if not description:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "description não pode ser vazia")
    files = [str(item) for item in (affected_files or []) if str(item).strip()]
    temporal = TemporalFilter.create(as_of, [domain] if domain else None)
    query_vector, embedding_unavailable = try_query_embedding(settings, description)
    mode = "hybrid" if query_vector is not None else "lexical"

    try:
        with connect(settings) as conn:
            candidates = hybrid_search(
                conn,
                query=description,
                temporal=temporal,
                limit=settings.validation_candidate_limit,
                candidates=settings.validation_candidate_limit,
                rrf_k=settings.rrf_k,
                query_embedding=query_vector,
            )
            candidates = rerank_rules(description, candidates, settings)

            violations: list[dict[str, Any]] = []
            warnings: list[dict[str, Any]] = []
            for rule in candidates:
                violation: Violation | None = evaluate_rule(
                    rule_code=rule["code"],
                    version=rule["version"],
                    content_hash=rule["content_hash"],
                    content=rule["content"],
                    natural_language=rule["natural_language"],
                    description=description,
                    affected_files=files,
                    valid_from=_valid_from(rule),
                )
                if violation is None:
                    continue
                entry = violation.to_dict()
                entry["score"] = rule["score"]
                if violation.decision == "BLOCK" and violation.confidence < settings.min_confidence:
                    entry["decision"] = "WARN"
                    entry["severity_downgraded"] = True
                    entry["reason"] = (
                        f"{entry['reason']} (confiança {violation.confidence} < "
                        f"{settings.min_confidence}: rebaixado para WARN)"
                    )
                    warnings.append(entry)
                elif violation.decision == "BLOCK":
                    violations.append(entry)
                else:
                    warnings.append(entry)

            decision = "BLOCK" if violations else ("WARN" if warnings else "PASS")
            cited = violations + warnings
            context = {
                "kind": "validation",
                "description": description,
                "affected_files": files,
                "domain": domain,
                "as_of": temporal.as_of.isoformat(),
                "retrieval_mode": mode,
                "embedding_unavailable": embedding_unavailable,
                "evaluated_rules": [
                    {"code": rule["code"], "version": rule["version"]} for rule in candidates
                ],
            }
            with conn.transaction():
                manifest_id = record_manifest(
                    conn,
                    context=context,
                    rules_used=rules_used_entries(cited),
                    decision=decision,
                )
                insert_audit(
                    conn,
                    entity="manifest",
                    entity_id=manifest_id,
                    action=decision.lower(),
                    actor="mcp:validar_alteracao",
                    payload={
                        "query_hash": query_hash(context),
                        "decision": decision,
                        "rules_used": rules_used_entries(cited),
                    },
                )
            return {
                "decision": decision,
                "violations": violations,
                "warnings": warnings,
                "manifest_id": manifest_id,
                "retrieval_mode": mode,
                "embedding_unavailable": embedding_unavailable,
                "evaluated_rules": len(candidates),
            }
    except IfabricaError as exc:
        if exc.code != ErrorCode.DB_UNAVAILABLE:
            raise
        # Falha fechada: sem base de regras, a alteração é bloqueada.
        return {
            "decision": "BLOCK",
            "violations": [],
            "warnings": [],
            "manifest_id": None,
            "errors": [{"code": str(ErrorCode.DB_UNAVAILABLE), "message": exc.message}],
            "retrieval_mode": mode,
            "embedding_unavailable": embedding_unavailable,
            "evaluated_rules": 0,
        }
