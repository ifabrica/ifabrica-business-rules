"""Testes unitários do gate: coleta de contexto git e instalação de hooks."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

from ifabrica.cli.hooks import MANAGED_MARKER, install_hooks, resolve_ifabrica_executable
from ifabrica.errors import IfabricaError
from ifabrica.gate.common import GateContextError
from ifabrica.gate.pre_commit import collect_staged_context
from ifabrica.gate.pre_push import collect_range_context


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return completed.stdout


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.name", "Test Dev")
    _git(path, "config", "user.email", "dev@example.com")
    return path


def _commit_all(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


def test_staged_context_collects_files_message_and_added_lines(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    (repo / "src").mkdir()
    (repo / "src" / "refunds.py").write_text("print('ok')\n", encoding="utf-8")
    _commit_all(repo, "chore: inicial")
    (repo / "src" / "refunds.py").write_text(
        "print('ok')\n# reembolso automatico de R$ 800 sem aprovacao\n", encoding="utf-8"
    )
    _git(repo, "add", "src/refunds.py")
    commit_msg = repo / ".git" / "COMMIT_EDITMSG"
    commit_msg.write_text("feat: reembolso sem aprovacao\n# comentário ignorado\n", encoding="utf-8")

    context = collect_staged_context(repo)
    assert context.affected_files == ["src/refunds.py"]
    assert "feat: reembolso sem aprovacao" in context.description
    assert "comentário ignorado" not in context.description
    assert "reembolso automatico de R$ 800 sem aprovacao" in context.description
    assert "Arquivos alterados: src/refunds.py" in context.description


def test_staged_context_respects_description_override(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    (repo / "a.txt").write_text("novo\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    context = collect_staged_context(repo, description_override="descrição manual")
    assert context.description.startswith("descrição manual")
    assert context.affected_files == ["a.txt"]


def test_staged_context_empty_when_nothing_staged(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    _commit_all(repo, "chore: inicial")
    assert collect_staged_context(repo).is_empty


def test_range_context_aggregates_commits(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    (repo / "a.txt").write_text("um\n", encoding="utf-8")
    _commit_all(repo, "chore: base")
    (repo / "b.py").write_text("# desconto de 70%\n", encoding="utf-8")
    _commit_all(repo, "feat: desconto de 70%")
    context = collect_range_context(repo, "HEAD~1..HEAD")
    assert context.affected_files == ["b.py"]
    assert "feat: desconto de 70%" in context.description
    assert "# desconto de 70%" in context.description


def test_range_context_invalid_range_raises(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    (repo / "a.txt").write_text("um\n", encoding="utf-8")
    _commit_all(repo, "chore: base")
    with pytest.raises(GateContextError):
        collect_range_context(repo, "origin/main..HEAD")


def test_collect_staged_outside_git_repo_raises(tmp_path: Path) -> None:
    with pytest.raises(GateContextError):
        collect_staged_context(tmp_path)


def test_install_hooks_creates_executable_managed_hooks(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    result = install_hooks(repo)
    names = [path.name for path in result.installed]
    assert names == ["pre-commit", "pre-push"]
    pre_commit = (repo / ".git" / "hooks" / "pre-commit").read_text(encoding="utf-8")
    pre_push = (repo / ".git" / "hooks" / "pre-push").read_text(encoding="utf-8")
    assert MANAGED_MARKER in pre_commit
    assert "validate --staged" in pre_commit
    assert "validate --range origin/main..HEAD" in pre_push
    assert resolve_ifabrica_executable() in pre_commit
    for path in result.installed:
        assert os.stat(path).st_mode & stat.S_IXUSR


def test_install_hooks_refuses_unmanaged_hook_without_force(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    existing = hooks / "pre-commit"
    existing.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
    with pytest.raises(IfabricaError) as exc:
        install_hooks(repo)
    assert exc.value.code == "INVALID_CONTENT"
    assert existing.read_text(encoding="utf-8") == "#!/bin/sh\necho custom\n"

    result = install_hooks(repo, force=True)
    assert MANAGED_MARKER in existing.read_text(encoding="utf-8")
    assert any(backup.name == "pre-commit.ifabrica.bak" for backup in result.backups)


def test_install_hooks_is_idempotent(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    install_hooks(repo)
    result = install_hooks(repo)
    assert result.backups == ()
    assert MANAGED_MARKER in (repo / ".git" / "hooks" / "pre-commit").read_text(encoding="utf-8")


def test_install_hooks_on_non_repo_raises(tmp_path: Path) -> None:
    with pytest.raises(IfabricaError) as exc:
        install_hooks(tmp_path)
    assert exc.value.code == "INVALID_CONTENT"
