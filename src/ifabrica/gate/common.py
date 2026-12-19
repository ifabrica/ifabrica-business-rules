"""Utilidades git compartilhadas pelo gate (subprocesso, sem dependência de GitPython)."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

MAX_DIFF_CHARS = 6000


class GateContextError(Exception):
    """Falha ao coletar o contexto da alteração (o gate deve falhar fechado)."""


@dataclass(frozen=True)
class ChangeContext:
    description: str
    affected_files: list[str]

    @property
    def is_empty(self) -> bool:
        return not self.description.strip() and not self.affected_files


def run_git(project: Path, *args: str) -> str:
    try:
        completed = subprocess.run(
            ["git", "-C", str(project), *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GateContextError("git não encontrado no PATH") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise GateContextError(f"git {' '.join(args)} falhou: {detail}")
    return completed.stdout


def git_path(project: Path, name: str) -> Path:
    raw = run_git(project, "rev-parse", "--git-path", name).strip()
    path = Path(raw)
    return path if path.is_absolute() else (project / path).resolve()


def added_lines(diff_text: str, limit: int = MAX_DIFF_CHARS) -> str:
    lines: list[str] = []
    for line in diff_text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            content = line[1:].strip()
            if content:
                lines.append(content)
    return "\n".join(lines)[:limit]


def build_description(headline: str, files: list[str], additions: str) -> str:
    parts: list[str] = []
    if headline.strip():
        parts.append(headline.strip())
    if files:
        parts.append("Arquivos alterados: " + ", ".join(files))
    if additions.strip():
        parts.append("Linhas adicionadas:\n" + additions.strip())
    return "\n\n".join(parts)


def read_commit_message(project: Path) -> str:
    try:
        path = git_path(project, "COMMIT_EDITMSG")
        if not path.exists():
            return ""
        lines = [
            line
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
            if not line.lstrip().startswith("#")
        ]
        return "\n".join(lines).strip()
    except GateContextError:
        return ""
