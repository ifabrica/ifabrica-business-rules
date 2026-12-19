"""Coleta de contexto para o hook `pre-push` (`ifabrica validate --range A..B`)."""

from __future__ import annotations

from pathlib import Path

from ifabrica.gate.common import (
    ChangeContext,
    GateContextError,
    added_lines,
    build_description,
    run_git,
)


def collect_range_context(
    project: Path | str,
    range_spec: str,
    *,
    description_override: str | None = None,
) -> ChangeContext:
    """Coleta arquivos, mensagens de commit e linhas adicionadas do intervalo `A..B`."""
    project = Path(project)
    files = [
        line.strip()
        for line in run_git(project, "diff", "--name-only", range_spec).splitlines()
        if line.strip()
    ]
    additions = added_lines(run_git(project, "diff", "--unified=0", range_spec))
    messages = run_git(project, "log", "--format=%B%n", range_spec)
    headline = (description_override or "").strip()
    if not headline:
        headline = "\n".join(line.strip() for line in messages.splitlines() if line.strip())
    if not files and not additions and not headline:
        return ChangeContext(description="", affected_files=[])
    if not headline:
        headline = f"Alterações no intervalo {range_spec}"
    return ChangeContext(
        description=build_description(headline, files, additions),
        affected_files=files,
    )


__all__ = ["ChangeContext", "GateContextError", "collect_range_context"]
