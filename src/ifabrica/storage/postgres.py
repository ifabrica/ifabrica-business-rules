"""PostgreSQL como fonte de verdade: conexão, migrações, propostas, tokens e auditoria."""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta
from importlib import resources
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ifabrica.config import Settings, get_settings
from ifabrica.domain.hashing import sha256_hex
from ifabrica.errors import ErrorCode, IfabricaError
from ifabrica.retrieval.hybrid_search import vector_literal
from ifabrica.retrieval.temporal_filter import ensure_aware, parse_as_of, utcnow

DbConnection = psycopg.Connection[dict[str, Any]]


@contextmanager
def connect(
    settings: Settings | None = None,
    *,
    readonly: bool = False,
    url: str | None = None,
) -> Iterator[DbConnection]:
    """Abre conexão com Postgres; erros de conexão viram `DB_UNAVAILABLE`."""
    settings = settings or get_settings()
    dsn = url or (settings.read_database_url if readonly else settings.database_url)
    try:
        conn = psycopg.connect(
            dsn,
            connect_timeout=settings.db_connect_timeout,
            row_factory=dict_row,
        )
    except psycopg.OperationalError as exc:
        raise IfabricaError(
            ErrorCode.DB_UNAVAILABLE, f"não foi possível conectar ao PostgreSQL: {exc}"
        ) from exc
    try:
        try:
            yield conn
        except psycopg.OperationalError as exc:
            _safe_rollback(conn)
            raise IfabricaError(
                ErrorCode.DB_UNAVAILABLE, f"conexão com o PostgreSQL foi perdida: {exc}"
            ) from exc
        except BaseException:
            _safe_rollback(conn)
            raise
        conn.commit()
    finally:
        conn.close()


def _safe_rollback(conn: DbConnection) -> None:
    with suppress(psycopg.Error):
        conn.rollback()


# ---------------------------------------------------------------------------
# Migrações
# ---------------------------------------------------------------------------


def apply_migrations(settings: Settings | None = None, url: str | None = None) -> list[str]:
    """Aplica os arquivos SQL de `storage/migrations` ainda não registrados."""
    settings = settings or get_settings()
    migrations_dir = resources.files("ifabrica.storage").joinpath("migrations")
    files = sorted(
        (entry for entry in migrations_dir.iterdir() if entry.name.endswith(".sql")),
        key=lambda entry: entry.name,
    )
    applied_now: list[str] = []
    with connect(settings, url=url) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version    TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        conn.commit()
        applied = {row["version"] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()}
        for entry in files:
            version = entry.name
            if version in applied:
                continue
            sql = entry.read_text(encoding="utf-8")
            with conn.transaction():
                conn.execute(sql)
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
            applied_now.append(version)
    return applied_now


# ---------------------------------------------------------------------------
# Auditoria
# ---------------------------------------------------------------------------


def insert_audit(
    conn: DbConnection,
    *,
    entity: str,
    entity_id: uuid.UUID | str,
    action: str,
    actor: str,
    payload: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO rule_audit_log (entity, entity_id, action, actor, payload)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (entity, entity_id, action, actor, Jsonb(payload) if payload is not None else None),
    )


def insert_audit_standalone(
    *,
    entity: str,
    action: str,
    actor: str,
    payload: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> bool:
    """Registra auditoria em conexão própria; nunca levanta exceção (retorna sucesso)."""
    try:
        with connect(settings) as conn:
            insert_audit(
                conn,
                entity=entity,
                entity_id=uuid.uuid4(),
                action=action,
                actor=actor,
                payload=payload,
            )
            conn.commit()
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Leitura de regras / versões
# ---------------------------------------------------------------------------


def _version_row(row: dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    for field in ("valid_from", "valid_to", "transaction_time"):
        value = result.get(field)
        if isinstance(value, datetime):
            result[field] = value.isoformat()
    if result.get("id") is not None:
        result["id"] = str(result["id"])
    if result.get("rule_id") is not None:
        result["rule_id"] = str(result["rule_id"])
    return result


def fetch_rule(conn: DbConnection, code: str) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT id, code, domain, created_at FROM business_rules WHERE code = %s", (code,)
    ).fetchone()


def fetch_rule_version(conn: DbConnection, code: str, version: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT rv.id, rv.rule_id, r.code, r.domain, rv.version, rv.content, rv.natural_language,
               rv.valid_from, rv.valid_to, rv.transaction_time, rv.author, rv.status,
               rv.source_ref, rv.content_hash
        FROM rule_versions rv
        JOIN business_rules r ON r.id = rv.rule_id
        WHERE r.code = %s AND rv.version = %s
        """,
        (code, int(version)),
    ).fetchone()
    return _version_row(row) if row else None


def list_rule_versions(
    conn: DbConnection,
    code: str,
    from_: datetime | str | None = None,
    to: datetime | str | None = None,
) -> list[dict[str, Any]]:
    from_dt = ensure_aware(parse_as_of(from_)) if from_ is not None else None
    to_dt = ensure_aware(parse_as_of(to)) if to is not None else None
    rows = conn.execute(
        """
        SELECT rv.id, rv.rule_id, r.code, r.domain, rv.version, rv.content, rv.natural_language,
               rv.valid_from, rv.valid_to, rv.transaction_time, rv.author, rv.status,
               rv.source_ref, rv.content_hash
        FROM rule_versions rv
        JOIN business_rules r ON r.id = rv.rule_id
        WHERE r.code = %(code)s
          AND (%(from_ts)s::timestamptz IS NULL
               OR rv.valid_to IS NULL OR rv.valid_to > %(from_ts)s::timestamptz)
          AND (%(to_ts)s::timestamptz IS NULL
               OR rv.valid_from < %(to_ts)s::timestamptz)
        ORDER BY rv.version ASC
        """,
        {"code": code, "from_ts": from_dt, "to_ts": to_dt},
    ).fetchall()
    return [_version_row(row) for row in rows]


# ---------------------------------------------------------------------------
# Propostas e aprovação
# ---------------------------------------------------------------------------


def parse_uuid(value: Any, code: ErrorCode) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise IfabricaError(code, f"identificador inválido: {value!r}") from exc


def create_proposal(
    conn: DbConnection,
    *,
    rule_code: str,
    domain: str,
    content: dict[str, Any],
    natural_language: str,
    content_hash: str,
    justification: str,
    source_ref: str | None,
    author: str,
    embedding: list[float] | None = None,
) -> dict[str, Any]:
    """Cria a proposta (versão `proposed`) e a registra na fila de aprovação."""
    now = utcnow()
    version_id = uuid.uuid4()
    proposal_id = uuid.uuid4()
    embedding_literal = vector_literal(embedding) if embedding is not None else None
    with conn.transaction():
        conn.execute(
            "INSERT INTO business_rules (code, domain) VALUES (%s, %s) ON CONFLICT (code) DO NOTHING",
            (rule_code, domain),
        )
        rule = conn.execute(
            "SELECT id, code, domain FROM business_rules WHERE code = %s FOR UPDATE", (rule_code,)
        ).fetchone()
        if rule is None:
            raise IfabricaError(ErrorCode.DB_UNAVAILABLE, f"regra '{rule_code}' não encontrada após upsert")
        if rule["domain"] != domain:
            raise IfabricaError(
                ErrorCode.INVALID_CONTENT,
                f"domínio divergente: {rule_code} pertence a '{rule['domain']}', não a '{domain}'",
            )
        pending = conn.execute(
            """
            SELECT proposal_id FROM rule_approvals
            WHERE rule_id = %s AND approved_at IS NULL AND rejected_at IS NULL
            """,
            (rule["id"],),
        ).fetchone()
        if pending is not None:
            raise IfabricaError(
                ErrorCode.CONFLICT_DETECTED,
                f"já existe proposta pendente para {rule_code}: {pending['proposal_id']}",
            )
        next_row = conn.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next FROM rule_versions WHERE rule_id = %s",
            (rule["id"],),
        ).fetchone()
        if next_row is None:
            raise IfabricaError(
                ErrorCode.DB_UNAVAILABLE, f"não foi possível calcular a próxima versão de {rule_code}"
            )
        next_version = next_row["next"]
        conn.execute(
            """
            INSERT INTO rule_versions (
                id, rule_id, version, content, natural_language, embedding, valid_from, valid_to,
                transaction_time, author, status, source_ref, content_hash
            ) VALUES (
                %(id)s, %(rule_id)s, %(version)s, %(content)s, %(natural_language)s,
                %(embedding)s::vector, %(valid_from)s, NULL, %(now)s, %(author)s, 'proposed',
                %(source_ref)s, %(content_hash)s
            )
            """,
            {
                "id": version_id,
                "rule_id": rule["id"],
                "version": next_version,
                "content": Jsonb(content),
                "natural_language": natural_language,
                "embedding": embedding_literal,
                "valid_from": now,
                "now": now,
                "author": author,
                "source_ref": source_ref,
                "content_hash": content_hash,
            },
        )
        conn.execute(
            """
            INSERT INTO rule_approvals (
                proposal_id, rule_id, proposed_version, justification, created_at
            ) VALUES (%s, %s, %s, %s, %s)
            """,
            (proposal_id, rule["id"], next_version, justification, now),
        )
        insert_audit(
            conn,
            entity="proposal",
            entity_id=proposal_id,
            action="proposed",
            actor=author,
            payload={
                "rule_code": rule_code,
                "version": next_version,
                "content_hash": content_hash,
                "source_ref": source_ref,
            },
        )
    return {
        "proposal_id": str(proposal_id),
        "status": "proposed",
        "rule_code": rule_code,
        "version": next_version,
        "content_hash": content_hash,
    }


def _validate_approval_token(
    conn: DbConnection,
    *,
    token: str | None,
    approver: str,
    now: datetime,
) -> str:
    """Valida o token (uso único, validade, emissor) e devolve o hash; não o consome."""
    if not token or not token.strip():
        raise IfabricaError(ErrorCode.APPROVAL_TOKEN_INVALID, "token de aprovação ausente")
    token_hash = sha256_hex(token.strip())
    row = conn.execute(
        "SELECT id, approver, expires_at, used_at FROM approval_tokens WHERE token_hash = %s FOR UPDATE",
        (token_hash,),
    ).fetchone()
    if row is None:
        raise IfabricaError(ErrorCode.APPROVAL_TOKEN_INVALID, "token de aprovação inválido")
    if row["used_at"] is not None:
        raise IfabricaError(ErrorCode.APPROVAL_TOKEN_INVALID, "token de aprovação já utilizado")
    if ensure_aware(row["expires_at"]) <= now:
        raise IfabricaError(ErrorCode.APPROVAL_TOKEN_INVALID, "token de aprovação expirado")
    if row["approver"] != approver:
        raise IfabricaError(
            ErrorCode.APPROVAL_TOKEN_INVALID,
            f"token emitido para '{row['approver']}', não para '{approver}'",
        )
    return token_hash


def _mark_token_used(conn: DbConnection, *, token_hash: str, proposal_id: uuid.UUID, now: datetime) -> None:
    conn.execute(
        "UPDATE approval_tokens SET used_at = %s, used_for = %s WHERE token_hash = %s",
        (now, proposal_id, token_hash),
    )


def _lock_pending_proposal(
    conn: DbConnection, proposal_id: Any
) -> tuple[uuid.UUID, dict[str, Any], dict[str, Any]]:
    pid = parse_uuid(proposal_id, ErrorCode.PROPOSAL_NOT_FOUND)
    proposal = conn.execute(
        "SELECT * FROM rule_approvals WHERE proposal_id = %s FOR UPDATE", (pid,)
    ).fetchone()
    if proposal is None:
        raise IfabricaError(ErrorCode.PROPOSAL_NOT_FOUND, f"proposta não encontrada: {proposal_id}")
    rule = conn.execute(
        "SELECT id, code, domain FROM business_rules WHERE id = %s", (proposal["rule_id"],)
    ).fetchone()
    if rule is None:
        raise IfabricaError(
            ErrorCode.CONFLICT_DETECTED,
            f"regra da proposta não encontrada: {proposal['rule_id']}",
        )
    return pid, proposal, rule


def _ensure_pending(proposal: dict[str, Any]) -> None:
    if proposal["approved_at"] is not None or proposal["rejected_at"] is not None:
        raise IfabricaError(ErrorCode.CONFLICT_DETECTED, "proposta já foi resolvida")


def approve_proposal(
    conn: DbConnection,
    *,
    proposal_id: str,
    approver: str,
    token: str | None,
) -> dict[str, Any]:
    """Ativa a versão proposta e encerra a versão ativa anterior (valid_to = agora)."""
    now = utcnow()
    with conn.transaction():
        pid, proposal, rule = _lock_pending_proposal(conn, proposal_id)
        token_hash = _validate_approval_token(conn, token=token, approver=approver, now=now)
        _ensure_pending(proposal)
        _mark_token_used(conn, token_hash=token_hash, proposal_id=pid, now=now)
        conn.execute(
            """
            UPDATE rule_versions SET status = 'superseded', valid_to = %s
            WHERE rule_id = %s AND status = 'active'
            """,
            (now, rule["id"]),
        )
        activated = conn.execute(
            """
            UPDATE rule_versions
            SET status = 'active', valid_from = %s, valid_to = NULL, transaction_time = %s
            WHERE rule_id = %s AND version = %s AND status = 'proposed'
            RETURNING id, content_hash
            """,
            (now, now, rule["id"], proposal["proposed_version"]),
        ).fetchone()
        if activated is None:
            raise IfabricaError(
                ErrorCode.CONFLICT_DETECTED,
                f"versão {proposal['proposed_version']} de {rule['code']} não está mais pendente",
            )
        conn.execute(
            "UPDATE rule_approvals SET approver = %s, approved_at = %s WHERE proposal_id = %s",
            (approver, now, pid),
        )
        payload = {
            "proposal_id": str(pid),
            "rule_code": rule["code"],
            "version": proposal["proposed_version"],
            "content_hash": activated["content_hash"],
        }
        insert_audit(
            conn, entity="proposal", entity_id=pid, action="approved", actor=approver, payload=payload
        )
        insert_audit(
            conn,
            entity="rule_version",
            entity_id=activated["id"],
            action="activated",
            actor=approver,
            payload=payload,
        )
    return {
        "proposal_id": str(pid),
        "rule_code": rule["code"],
        "version": proposal["proposed_version"],
        "status": "active",
        "content_hash": activated["content_hash"],
    }


def reject_proposal(
    conn: DbConnection,
    *,
    proposal_id: str,
    approver: str,
    reason: str,
    token: str | None,
) -> dict[str, Any]:
    """Rejeita a proposta; a versão fica com status `rejected` e nunca é retrievada."""
    now = utcnow()
    with conn.transaction():
        pid, proposal, rule = _lock_pending_proposal(conn, proposal_id)
        token_hash = _validate_approval_token(conn, token=token, approver=approver, now=now)
        _ensure_pending(proposal)
        _mark_token_used(conn, token_hash=token_hash, proposal_id=pid, now=now)
        rejected = conn.execute(
            """
            UPDATE rule_versions SET status = 'rejected', transaction_time = %s
            WHERE rule_id = %s AND version = %s AND status = 'proposed'
            RETURNING id, content_hash
            """,
            (now, rule["id"], proposal["proposed_version"]),
        ).fetchone()
        if rejected is None:
            raise IfabricaError(
                ErrorCode.CONFLICT_DETECTED,
                f"versão {proposal['proposed_version']} de {rule['code']} não está mais pendente",
            )
        conn.execute(
            """
            UPDATE rule_approvals
            SET approver = %s, rejected_at = %s, rejection_reason = %s
            WHERE proposal_id = %s
            """,
            (approver, now, reason, pid),
        )
        payload = {
            "proposal_id": str(pid),
            "rule_code": rule["code"],
            "version": proposal["proposed_version"],
            "reason": reason,
        }
        insert_audit(
            conn, entity="proposal", entity_id=pid, action="rejected", actor=approver, payload=payload
        )
        insert_audit(
            conn,
            entity="rule_version",
            entity_id=rejected["id"],
            action="rejected",
            actor=approver,
            payload=payload,
        )
    return {
        "proposal_id": str(pid),
        "rule_code": rule["code"],
        "version": proposal["proposed_version"],
        "status": "rejected",
    }


def issue_approval_token(conn: DbConnection, *, approver: str, ttl_minutes: int) -> dict[str, Any]:
    """Emite token de uso único (chamado apenas pelo CLI, nunca por ferramenta MCP)."""
    approver = (approver or "").strip()
    if not approver:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "approver é obrigatório")
    if ttl_minutes <= 0:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "ttl_minutes deve ser positivo")
    token = secrets.token_urlsafe(32)
    token_id = uuid.uuid4()
    now = utcnow()
    expires_at = now + timedelta(minutes=ttl_minutes)
    conn.execute(
        """
        INSERT INTO approval_tokens (id, token_hash, approver, issued_at, expires_at)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (token_id, sha256_hex(token), approver, now, expires_at),
    )
    insert_audit(
        conn,
        entity="token",
        entity_id=token_id,
        action="issued",
        actor=approver,
        payload={"approver": approver, "expires_at": expires_at.isoformat()},
    )
    conn.commit()
    return {
        "token": token,
        "token_id": str(token_id),
        "approver": approver,
        "expires_at": expires_at.isoformat(),
        "ttl_minutes": ttl_minutes,
    }
