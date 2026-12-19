"""Motor determinístico de avaliação de regras (condition/action/exceptions)."""

from __future__ import annotations

import fnmatch
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import ValidationError

from ifabrica.domain.models import Action, Condition, RuleContent, validate_rule_content

_MONEY_RE = re.compile(r"r\$\s*(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)")
_PERCENT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_WS_RE = re.compile(r"\s+")

Decision = Literal["BLOCK", "WARN", "PASS"]


def normalize(text: str) -> str:
    """Minúsculas, sem acentos, espaços colapsados — base para casamento determinístico."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _WS_RE.sub(" ", stripped.lower()).strip()


def extract_amount(text: str) -> float | None:
    """Maior valor monetário em reais encontrado no texto (`R$ 1.234,56`)."""
    matches = _MONEY_RE.findall(normalize(text))
    if not matches:
        return None
    values: list[float] = []
    for raw in matches:
        cleaned = raw.replace(".", "").replace(",", ".")
        try:
            values.append(float(cleaned))
        except ValueError:  # pragma: no cover - regex garante o formato
            continue
    return max(values) if values else None


def extract_percent(text: str) -> float | None:
    """Maior percentual encontrado no texto (`70%`, `12,5%`)."""
    matches = _PERCENT_RE.findall(normalize(text))
    if not matches:
        return None
    values: list[float] = []
    for raw in matches:
        try:
            values.append(float(raw.replace(",", ".")))
        except ValueError:  # pragma: no cover
            continue
    return max(values) if values else None


def glob_match(path: str, pattern: str) -> bool:
    """Casamento de caminho com suporte a `**` (atravessa diretórios)."""
    path = path.replace("\\", "/").lstrip("./")
    pattern = pattern.replace("\\", "/").lstrip("./")
    if "**" not in pattern:
        return fnmatch.fnmatch(path, pattern)
    regex_parts: list[str] = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "*":
            if pattern[i : i + 2] == "**":
                if pattern[i : i + 3] == "**/":
                    regex_parts.append("(?:.*/)?")
                    i += 3
                    continue
                regex_parts.append(".*")
                i += 2
                continue
            regex_parts.append("[^/]*")
        elif ch == "?":
            regex_parts.append("[^/]")
        else:
            regex_parts.append(re.escape(ch))
        i += 1
    return re.fullmatch("".join(regex_parts), path) is not None


def _term_hits(term: str, description_norm: str) -> bool:
    return normalize(term) in description_norm


def condition_matches(
    condition: Condition,
    description_norm: str,
    affected_files: list[str],
    amount: float | None,
    percent: float | None,
) -> bool:
    """True se todos os grupos de critérios informados casam (AND entre grupos)."""
    if condition.description_any and not any(
        _term_hits(term, description_norm) for term in condition.description_any
    ):
        return False
    if condition.description_all and not all(
        _term_hits(term, description_norm) for term in condition.description_all
    ):
        return False
    if condition.files_any and not any(
        glob_match(path, pattern) for path in affected_files for pattern in condition.files_any
    ):
        return False
    if condition.amount_gte is not None and (amount is None or amount < condition.amount_gte):
        return False
    if condition.amount_lt is not None and (amount is None or amount >= condition.amount_lt):
        return False
    if condition.percent_gte is not None and (percent is None or percent < condition.percent_gte):
        return False
    return not (condition.percent_lt is not None and (percent is None or percent >= condition.percent_lt))


@dataclass(frozen=True)
class Violation:
    """Resultado de uma regra violada (cita proveniência completa)."""

    rule_code: str
    version: int
    content_hash: str
    severity: str
    decision: Decision
    reason: str
    confidence: float
    natural_language: str
    valid_from: datetime | None = None
    rule_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if data["valid_from"] is not None:
            data["valid_from"] = data["valid_from"].isoformat()
        return data


def _evaluate_action(action: Action, description_norm: str) -> tuple[bool, str, float]:
    """Retorna (violou, motivo, confiança)."""
    if action.forbids_any:
        hits = [term for term in action.forbids_any if _term_hits(term, description_norm)]
        if hits:
            return True, f"ação proibida detectada: '{hits[0]}'", 0.95
    if action.requires_any and not any(_term_hits(term, description_norm) for term in action.requires_any):
        required = " ou ".join(f"'{term}'" for term in action.requires_any)
        return True, f"controle obrigatório ausente: {required}", 0.88
    return False, "", 0.0


def evaluate_rule(
    *,
    rule_code: str,
    version: int,
    content_hash: str,
    content: dict[str, Any],
    natural_language: str,
    description: str,
    affected_files: list[str] | None = None,
    valid_from: datetime | None = None,
    rule_id: str | None = None,
) -> Violation | None:
    """Avalia uma regra contra uma alteração descrita.

    Retorna `Violation` apenas quando a condição casa, nenhuma exceção se aplica e a ação
    é violada. Regras cujo conteúdo não segue o schema são sinalizadas como WARN.
    """
    files = affected_files or []
    description_norm = normalize(description)
    amount = extract_amount(description)
    percent = extract_percent(description)

    try:
        parsed = validate_rule_content(content)
    except ValidationError as exc:
        return Violation(
            rule_code=rule_code,
            version=version,
            content_hash=content_hash,
            severity="medium",
            decision="WARN",
            reason=f"conteúdo da regra inválido para o motor declarativo: {exc.error_count()} erro(s)",
            confidence=0.5,
            natural_language=natural_language,
            valid_from=valid_from,
            rule_id=rule_id,
        )

    if not condition_matches(parsed.condition, description_norm, files, amount, percent):
        return None
    for exception in parsed.exceptions:
        if condition_matches(exception, description_norm, files, amount, percent):
            return None

    violated, reason, confidence = _evaluate_action(parsed.action, description_norm)
    if not violated:
        return None
    decision: Decision = "BLOCK" if parsed.severity == "high" else "WARN"
    return Violation(
        rule_code=rule_code,
        version=version,
        content_hash=content_hash,
        severity=parsed.severity,
        decision=decision,
        reason=reason,
        confidence=round(confidence, 2),
        natural_language=natural_language,
        valid_from=valid_from,
        rule_id=rule_id,
    )


def parse_rule_content_or_raise(content: dict[str, Any]) -> RuleContent:
    """Atalho reexportado para validação em tempo de escrita."""
    return validate_rule_content(content)
