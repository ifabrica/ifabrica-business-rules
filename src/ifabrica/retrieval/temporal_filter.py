"""Pré-filtro temporal obrigatório (aplicado ANTES de qualquer ranking)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from ifabrica.errors import ErrorCode, IfabricaError


def utcnow() -> datetime:
    return datetime.now(UTC)


def ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def parse_as_of(value: str | datetime | None) -> datetime:
    """Converte `as_of` (ISO-8601 ou data) em datetime UTC; `None` = agora."""
    if value is None:
        return utcnow()
    if isinstance(value, datetime):
        return ensure_aware(value)
    raw = value.strip()
    if not raw:
        return utcnow()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise IfabricaError(
            ErrorCode.INVALID_CONTENT,
            f"as_of inválido: {value!r} (use ISO-8601, ex.: 2026-06-01T00:00:00Z)",
        ) from exc
    return ensure_aware(parsed)


@dataclass(frozen=True)
class TemporalFilter:
    """Filtro de vigência + domínio.

    `status IN ('active','superseded')` cobre tanto a versão corrente quanto versões
    históricas que estavam vigentes em `as_of`. Rascunhos, propostas e rejeitadas nunca
    entram. Versões `superseded` fora da janela [valid_from, valid_to) são descartadas
    pelo próprio predicado temporal. Ver `docs/ADR/0013-status-vs-vigencia.md`.
    """

    as_of: datetime
    domains: tuple[str, ...] = ()

    @classmethod
    def create(
        cls, as_of: str | datetime | None = None, domains: list[str] | tuple[str, ...] | None = None
    ) -> TemporalFilter:
        normalized_domains = tuple(d.strip() for d in (domains or ()) if d and d.strip())
        return cls(as_of=parse_as_of(as_of), domains=normalized_domains)

    def where(self, rule_alias: str = "r", version_alias: str = "rv") -> tuple[str, dict]:
        """Retorna (cláusula SQL, parâmetros nomeados) do pré-filtro rígido."""
        params: dict = {"as_of": self.as_of}
        clauses = [
            f"{version_alias}.status IN ('active','superseded')",
            f"{version_alias}.valid_from <= %(as_of)s",
            f"({version_alias}.valid_to IS NULL OR %(as_of)s < {version_alias}.valid_to)",
        ]
        if self.domains:
            clauses.append(f"{rule_alias}.domain = ANY(%(domains)s)")
            params["domains"] = list(self.domains)
        return " AND ".join(clauses), params
