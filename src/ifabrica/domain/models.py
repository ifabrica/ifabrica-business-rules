"""Modelo declarativo de regra: condition / action / exceptions."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Severity = Literal["high", "medium", "low"]


def _check_terms(name: str, terms: list[str]) -> None:
    for term in terms:
        if not isinstance(term, str) or not term.strip():
            raise ValueError(f"{name} não pode conter termos vazios")


class Condition(BaseModel):
    """Critérios determinísticos que disparam a avaliação da regra.

    Todos os grupos informados precisam casar (AND entre grupos, OR dentro de cada lista).
    """

    model_config = ConfigDict(extra="forbid")

    description_any: list[str] = Field(default_factory=list)
    description_all: list[str] = Field(default_factory=list)
    files_any: list[str] = Field(default_factory=list)
    amount_gte: float | None = None
    amount_lt: float | None = None
    percent_gte: float | None = None
    percent_lt: float | None = None

    @model_validator(mode="after")
    def _validate(self) -> Condition:
        for name in ("description_any", "description_all", "files_any"):
            _check_terms(name, getattr(self, name))
        has_criteria = bool(self.description_any or self.description_all or self.files_any) or any(
            v is not None
            for v in (
                self.amount_gte,
                self.amount_lt,
                self.percent_gte,
                self.percent_lt,
            )
        )
        if not has_criteria:
            raise ValueError("condition precisa de ao menos um critério")
        for lo, hi, label in (
            (self.amount_gte, self.amount_lt, "amount"),
            (self.percent_gte, self.percent_lt, "percent"),
        ):
            if lo is not None and lo < 0:
                raise ValueError(f"{label}_gte não pode ser negativo")
            if lo is not None and hi is not None and lo >= hi:
                raise ValueError(f"{label}_gte deve ser menor que {label}_lt")
        return self


class Action(BaseModel):
    """Consequência esperada quando a condição casa."""

    model_config = ConfigDict(extra="forbid")

    message: str | None = None
    forbids_any: list[str] = Field(default_factory=list)
    requires_any: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate(self) -> Action:
        _check_terms("forbids_any", self.forbids_any)
        _check_terms("requires_any", self.requires_any)
        if not self.forbids_any and not self.requires_any:
            raise ValueError("action precisa de forbids_any e/ou requires_any")
        return self


class RuleContent(BaseModel):
    """Conteúdo estruturado versionado de uma regra de negócio."""

    model_config = ConfigDict(extra="forbid")

    severity: Severity
    condition: Condition
    action: Action
    exceptions: list[Condition] = Field(default_factory=list)
    rationale: str | None = None

    @model_validator(mode="after")
    def _validate(self) -> RuleContent:
        if self.rationale is not None and not self.rationale.strip():
            raise ValueError("rationale não pode ser vazio quando informado")
        return self


def validate_rule_content(content: dict) -> RuleContent:
    """Valida e normaliza o conteúdo estruturado de uma regra."""
    return RuleContent.model_validate(content)
