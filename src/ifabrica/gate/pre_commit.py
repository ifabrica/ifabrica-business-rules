"""Coleta de contexto para o hook `pre-commit` (`ifabrica validate --staged`)."""

from __future__ import annotations

from pathlib import Path

from ifabrica.gate.common import (
    ChangeContext,
    GateContextError,
    added_lines,
    build_description,
    read_commit_message,
    run_git,
)


def collect_staged_context(
    project: Path | str = ".", *, description_override: str | None = None
) -> ChangeContext:
    """Coleta arquivos staged, mensagem do commit e linhas adicionadas do diff staged."""
    project = Path(project)
    files = [
        line.strip()
        for line in run_git(project, "diff", "--cached", "--name-only").splitlines()
        if line.strip()
    ]
    additions = added_lines(run_git(project, "diff", "--cached", "--unified=0"))
    if not files and not additions and not (description_override or "").strip():
        return ChangeContext(description="", affected_files=[])
    headline = (description_override or "").strip() or read_commit_message(project)
    if not headline:
        headline = "Alteração preparada para commit (sem mensagem)"
    return ChangeContext(
        description=build_description(headline, files, additions),
        affected_files=files,
    )


__all__ = ["ChangeContext", "GateContextError", "collect_staged_context"]
