"""Instalação de git hooks gerenciados pelo ifabrica (pre-commit e pre-push)."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ifabrica.errors import ErrorCode, IfabricaError

MANAGED_MARKER = "# ifabrica-business-rules managed hook"

PRE_COMMIT_BODY = "validate --staged"
PRE_PUSH_BODY = "validate --range origin/main..HEAD"


@dataclass(frozen=True)
class HookInstallResult:
    hooks_dir: Path
    installed: tuple[Path, ...]
    backups: tuple[Path, ...]


def resolve_ifabrica_executable() -> str:
    """Caminho absoluto do CLI para os hooks funcionarem em clientes git sem PATH do venv."""
    candidate = shutil.which("ifabrica")
    if candidate:
        return str(Path(candidate).resolve())
    argv0 = Path(sys.argv[0])
    if argv0.exists():
        return str(argv0.resolve())
    return "ifabrica"


def _hooks_dir(project: Path) -> Path:
    try:
        completed = subprocess.run(
            ["git", "-C", str(project), "rev-parse", "--git-path", "hooks"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        raise IfabricaError(
            ErrorCode.INVALID_CONTENT, f"'{project}' não é um repositório git: {exc}"
        ) from exc
    raw = completed.stdout.strip()
    path = Path(raw)
    if not path.is_absolute():
        path = (project / path).resolve()
    return path


def render_hook(name: str, body: str, executable: str) -> str:
    quoted = shlex.quote(executable)
    return (
        "#!/bin/sh\n"
        f"{MANAGED_MARKER} ({name})\n"
        "# Não edite manualmente: reinstale com `ifabrica install-hooks`.\n"
        f"exec {quoted} {body}\n"
    )


def install_hooks(project: Path, *, force: bool = False) -> HookInstallResult:
    """Instala `.git/hooks/pre-commit` e `.git/hooks/pre-push` no projeto informado."""
    project = Path(project).resolve()
    if not project.exists():
        raise IfabricaError(ErrorCode.INVALID_CONTENT, f"projeto não encontrado: {project}")
    hooks_dir = _hooks_dir(project)
    hooks_dir.mkdir(parents=True, exist_ok=True)
    executable = resolve_ifabrica_executable()
    installed: list[Path] = []
    backups: list[Path] = []
    for name, body in (("pre-commit", PRE_COMMIT_BODY), ("pre-push", PRE_PUSH_BODY)):
        target = hooks_dir / name
        if target.exists():
            existing = target.read_text(encoding="utf-8", errors="replace")
            if MANAGED_MARKER not in existing:
                if not force:
                    raise IfabricaError(
                        ErrorCode.INVALID_CONTENT,
                        f"hook existente não gerenciado pelo ifabrica: {target} "
                        "(use --force para sobrescrever)",
                    )
                backup = target.with_name(f"{name}.ifabrica.bak")
                shutil.copy2(target, backup)
                backups.append(backup)
        target.write_text(render_hook(name, body, executable), encoding="utf-8")
        os.chmod(target, 0o755)
        installed.append(target)
    return HookInstallResult(hooks_dir=hooks_dir, installed=tuple(installed), backups=tuple(backups))
