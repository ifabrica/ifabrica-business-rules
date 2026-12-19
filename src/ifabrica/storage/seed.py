"""Carga de regras seed (YAML/JSON) para o projeto-exemplo e testes de integração."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from psycopg.types.json import Jsonb

from ifabrica.config import Settings, get_settings
from ifabrica.domain.hashing import canonical_content_hash
from ifabrica.domain.identifiers import validate_domain, validate_rule_code
from ifabrica.domain.models import RuleContent, validate_rule_content
from ifabrica.embeddings import get_embedding_provider
from ifabrica.errors import ErrorCode, IfabricaError
from ifabrica.retrieval.hybrid_search import vector_literal
from ifabrica.retrieval.temporal_filter import parse_as_of, utcnow
from ifabrica.storage.postgres import connect, insert_audit


@dataclass(frozen=True)
class SeedVersion:
    version: int
    valid_from: datetime
    valid_to: datetime | None
    natural_language: str
    content: dict[str, Any]
    content_hash: str
    source_ref: str | None
    author: str


@dataclass(frozen=True)
class SeedRule:
    rule_code: str
    domain: str
    versions: tuple[SeedVersion, ...]


def _parse_version(rule_code: str, domain: str, raw: dict[str, Any]) -> SeedVersion:
    if not isinstance(raw, dict):
        raise IfabricaError(ErrorCode.INVALID_CONTENT, f"{rule_code}: versão deve ser um objeto")
    try:
        version = int(raw["version"])
        natural_language = str(raw["natural_language"]).strip()
        valid_from = parse_as_of(raw["valid_from"])
    except (KeyError, TypeError, ValueError) as exc:
        raise IfabricaError(
            ErrorCode.INVALID_CONTENT, f"{rule_code}: versão incompleta ou inválida ({exc})"
        ) from exc
    if version < 1:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, f"{rule_code}: version deve ser >= 1")
    if not natural_language:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, f"{rule_code} v{version}: natural_language vazio")
    valid_to_raw = raw.get("valid_to")
    valid_to = parse_as_of(valid_to_raw) if valid_to_raw else None
    if valid_to is not None and valid_to <= valid_from:
        raise IfabricaError(
            ErrorCode.INVALID_CONTENT, f"{rule_code} v{version}: valid_to deve ser maior que valid_from"
        )
    parsed: RuleContent = validate_rule_content(raw.get("content", {}))
    content = parsed.model_dump(mode="json")
    return SeedVersion(
        version=version,
        valid_from=valid_from,
        valid_to=valid_to,
        natural_language=natural_language,
        content=content,
        content_hash=canonical_content_hash(rule_code, domain, content, natural_language),
        source_ref=raw.get("source_ref"),
        author=str(raw.get("author") or "seed"),
    )


def load_rule_documents(rules_dir: Path) -> list[dict[str, Any]]:
    """Lê arquivos `.yaml`, `.yml` e `.json` de um diretório (um ou vários documentos)."""
    if not rules_dir.exists():
        raise IfabricaError(ErrorCode.INVALID_CONTENT, f"diretório de regras não encontrado: {rules_dir}")
    docs: list[dict[str, Any]] = []
    files = sorted(
        p for p in rules_dir.iterdir() if p.is_file() and p.suffix.lower() in {".yaml", ".yml", ".json"}
    )
    for path in files:
        text = path.read_text(encoding="utf-8")
        try:
            loaded = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
        except Exception as exc:
            raise IfabricaError(ErrorCode.INVALID_CONTENT, f"erro ao ler {path.name}: {exc}") from exc
        if loaded is None:
            continue
        if isinstance(loaded, list):
            docs.extend(loaded)
        elif isinstance(loaded, dict) and isinstance(loaded.get("rules"), list):
            docs.extend(loaded["rules"])
        elif isinstance(loaded, dict):
            docs.append(loaded)
        else:
            raise IfabricaError(ErrorCode.INVALID_CONTENT, f"{path.name}: formato inesperado")
    return docs


def load_seed_rules(rules_dir: Path) -> list[SeedRule]:
    rules: list[SeedRule] = []
    seen_codes: set[str] = set()
    for doc in load_rule_documents(rules_dir):
        try:
            rule_code = validate_rule_code(doc["rule_code"])
            domain = validate_domain(doc["domain"])
            raw_versions = doc["versions"]
        except (KeyError, TypeError) as exc:
            raise IfabricaError(ErrorCode.INVALID_CONTENT, f"documento de regra inválido: {exc}") from exc
        if rule_code in seen_codes:
            raise IfabricaError(ErrorCode.INVALID_CONTENT, f"rule_code duplicado no seed: {rule_code}")
        seen_codes.add(rule_code)
        if not isinstance(raw_versions, list) or not raw_versions:
            raise IfabricaError(
                ErrorCode.INVALID_CONTENT, f"{rule_code}: 'versions' deve ser lista não vazia"
            )
        versions = [_parse_version(rule_code, domain, raw) for raw in raw_versions]
        numbers = [v.version for v in versions]
        if len(numbers) != len(set(numbers)):
            raise IfabricaError(ErrorCode.INVALID_CONTENT, f"{rule_code}: versões duplicadas")
        active = [v for v in versions if v.valid_to is None]
        if len(active) != 1:
            raise IfabricaError(
                ErrorCode.INVALID_CONTENT,
                f"{rule_code}: exatamente uma versão deve ter valid_to nulo (vigente)",
            )
        ordered = sorted(versions, key=lambda v: v.version)
        for prev, cur in zip(ordered, ordered[1:], strict=False):
            if prev.valid_to is None or prev.valid_to > cur.valid_from:
                raise IfabricaError(
                    ErrorCode.INVALID_CONTENT,
                    f"{rule_code}: janelas de vigência sobrepostas entre v{prev.version} e v{cur.version}",
                )
        rules.append(SeedRule(rule_code=rule_code, domain=domain, versions=tuple(ordered)))
    return rules


def _try_embeddings(settings: Settings, texts: list[str]) -> tuple[list[list[float]] | None, bool]:
    try:
        provider = get_embedding_provider(settings)
        if provider is None:
            return None, False
        return provider.embed_documents(texts), True
    except IfabricaError:
        return None, False
    except Exception:
        return None, False


def seed_rules(
    settings: Settings | None = None,
    rules_dir: Path | None = None,
    *,
    reset: bool = False,
    embed: bool = True,
) -> dict[str, Any]:
    """Insere regras seed; idempotente por (rule_code, version)."""
    settings = settings or get_settings()
    if rules_dir is None:
        rules_dir = Path("examples/ecommerce-demo/rules")
    rules = load_seed_rules(Path(rules_dir))
    texts = [v.natural_language for rule in rules for v in rule.versions]
    embeddings: list[list[float]] | None = None
    embedded = False
    if embed and texts:
        embeddings, embedded = _try_embeddings(settings, texts)

    inserted_rules = 0
    inserted_versions = 0
    now = utcnow()
    cursor = 0
    with connect(settings) as conn, conn.transaction():
        if reset:
            conn.execute(
                """
                TRUNCATE rule_audit_log, validation_manifests, rule_approvals,
                         approval_tokens, rule_versions, business_rules
                RESTART IDENTITY CASCADE
                """
            )
        for rule in rules:
            before = conn.execute(
                "SELECT id FROM business_rules WHERE code = %s", (rule.rule_code,)
            ).fetchone()
            if before is None:
                row = conn.execute(
                    "INSERT INTO business_rules (code, domain) VALUES (%s, %s) RETURNING id",
                    (rule.rule_code, rule.domain),
                ).fetchone()
                if row is None:
                    raise IfabricaError(
                        ErrorCode.DB_UNAVAILABLE,
                        f"não foi possível inserir a regra {rule.rule_code}",
                    )
                rule_id = row["id"]
                inserted_rules += 1
            else:
                rule_id = before["id"]
                stored = conn.execute(
                    "SELECT domain FROM business_rules WHERE id = %s", (rule_id,)
                ).fetchone()
                if stored is None:
                    raise IfabricaError(
                        ErrorCode.DB_UNAVAILABLE, f"regra {rule.rule_code} desapareceu durante o seed"
                    )
                stored_domain = stored["domain"]
                if stored_domain != rule.domain:
                    raise IfabricaError(
                        ErrorCode.INVALID_CONTENT,
                        f"{rule.rule_code}: domínio no banco ('{stored_domain}') "
                        f"difere do seed ('{rule.domain}')",
                    )
            for version in rule.versions:
                vector = embeddings[cursor] if embeddings is not None else None
                cursor += 1
                status = "active" if version.valid_to is None else "superseded"
                inserted = conn.execute(
                    """
                    INSERT INTO rule_versions (
                        rule_id, version, content, natural_language, embedding, valid_from,
                        valid_to, transaction_time, author, status, source_ref, content_hash
                    ) VALUES (
                        %(rule_id)s, %(version)s, %(content)s, %(natural_language)s,
                        %(embedding)s::vector, %(valid_from)s, %(valid_to)s, %(now)s,
                        %(author)s, %(status)s, %(source_ref)s, %(content_hash)s
                    )
                    ON CONFLICT (rule_id, version) DO NOTHING
                    RETURNING id
                    """,
                    {
                        "rule_id": rule_id,
                        "version": version.version,
                        "content": Jsonb(version.content),
                        "natural_language": version.natural_language,
                        "embedding": vector_literal(vector) if vector is not None else None,
                        "valid_from": version.valid_from,
                        "valid_to": version.valid_to,
                        "now": now,
                        "author": version.author,
                        "status": status,
                        "source_ref": version.source_ref,
                        "content_hash": version.content_hash,
                    },
                ).fetchone()
                if inserted is not None:
                    inserted_versions += 1
                    insert_audit(
                        conn,
                        entity="rule_version",
                        entity_id=inserted["id"],
                        action="seeded",
                        actor="seed",
                        payload={
                            "rule_code": rule.rule_code,
                            "version": version.version,
                            "status": status,
                            "content_hash": version.content_hash,
                        },
                    )
    return {
        "rules_total": len(rules),
        "rules_inserted": inserted_rules,
        "versions_inserted": inserted_versions,
        "versions_total": len(texts),
        "embedded": embedded,
        "reset": reset,
    }
