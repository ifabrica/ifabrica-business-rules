"""Integração ponta a ponta: git hooks + CLI + MCP + PostgreSQL + auditoria."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ifabrica.config import Settings
from ifabrica.storage.postgres import connect

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO_ROOT / "examples" / "ecommerce-demo"
CLI = [sys.executable, "-m", "ifabrica.cli.main"]


def _run(
    cmd: list[str], cwd: Path, *, env: dict[str, str] | None = None, timeout: int = 120
) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=env if env is not None else os.environ.copy(),
        timeout=timeout,
    )


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return _run(["git", *args], repo, env=env)


def _commit(repo: Path, message: str, *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return _git(
        repo,
        "-c",
        "user.name=Demo Dev",
        "-c",
        "user.email=dev@example.com",
        "commit",
        "-m",
        message,
        env=env,
    )


def _setup_repo(tmp_path: Path, *, install: bool = True) -> Path:
    repo = tmp_path / "demo"
    shutil.copytree(DEMO_DIR, repo)
    assert _git(repo, "init", "-q", "-b", "main").returncode == 0
    assert _git(repo, "add", "-A").returncode == 0
    initial = _commit(repo, "chore: versão inicial do e-commerce demo")
    assert initial.returncode == 0, initial.stdout + initial.stderr
    if install:
        installed = _run(CLI + ["install-hooks", "--project", str(repo)], repo)
        assert installed.returncode == 0, installed.stdout + installed.stderr
        hooks = repo / ".git" / "hooks"
        assert (hooks / "pre-commit").exists() and (hooks / "pre-push").exists()
    return repo


def _append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + "\n" + text + "\n", encoding="utf-8")


def test_pre_commit_blocks_violating_change_and_cites_rule(live_env: Settings, tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    with connect(live_env) as conn:
        before = conn.execute("SELECT count(*) AS c FROM validation_manifests").fetchone()["c"]

    _append(repo / "src" / "refunds.py", "# reembolso automatico de R$ 800 sem aprovacao de gerente")
    assert _git(repo, "add", "src/refunds.py").returncode == 0
    blocked = _commit(repo, "feat: reembolso automatico de R$ 800 sem aprovacao")

    assert blocked.returncode != 0
    output = blocked.stdout + blocked.stderr
    assert "alteração bloqueada" in output
    assert "FIN-REFUND-001" in output
    assert "v3" in output
    assert "R$ 500" in output
    assert "Manifest:" in output

    with connect(live_env) as conn:
        after = conn.execute("SELECT count(*) AS c FROM validation_manifests").fetchone()["c"]
        latest = conn.execute(
            "SELECT * FROM validation_manifests ORDER BY created_at DESC, id DESC LIMIT 1"
        ).fetchone()
    assert after == before + 1
    assert latest["decision"] == "BLOCK"
    assert latest["rules_used"][0]["code"] == "FIN-REFUND-001"
    assert latest["rules_used"][0]["version"] == 3
    assert len(latest["rules_used"][0]["content_hash"]) == 64


def test_pre_commit_allows_compliant_change(live_env: Settings, tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    _append(repo / "src" / "refunds.py", "# reembolso de R$ 800 com aprovacao de gerente")
    assert _git(repo, "add", "src/refunds.py").returncode == 0
    allowed = _commit(repo, "feat: reembolso de R$ 800 com aprovacao de gerente")
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    assert "PASS" in allowed.stdout + allowed.stderr


def test_pre_commit_warns_on_medium_severity(live_env: Settings, tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    _append(repo / "src" / "refunds.py", "# reembolso parcial sem o frete")
    assert _git(repo, "add", "src/refunds.py").returncode == 0
    warned = _commit(repo, "feat: reembolso parcial sem o frete")
    assert warned.returncode == 0, warned.stdout + warned.stderr
    output = warned.stdout + warned.stderr
    assert "avisos" in output
    assert "FIN-REFUND-002" in output


def test_bypass_allows_commit_and_is_audited(live_env: Settings, tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    _append(repo / "src" / "refunds.py", "# reembolso automatico de R$ 900 sem aprovacao")
    assert _git(repo, "add", "src/refunds.py").returncode == 0
    env = {**os.environ, "IFABRICA_BYPASS": "1"}
    bypassed = _commit(repo, "feat: reembolso automatico de R$ 900 sem aprovacao", env=env)
    assert bypassed.returncode == 0, bypassed.stdout + bypassed.stderr
    assert "GATE_BYPASS_ATTEMPT" in bypassed.stdout + bypassed.stderr

    with connect(live_env) as conn:
        rows = conn.execute(
            "SELECT actor, payload FROM rule_audit_log WHERE action = 'GATE_BYPASS_ATTEMPT'"
        ).fetchall()
    assert rows
    assert rows[-1]["payload"]["project"] == str(repo.resolve())


def test_gate_fails_closed_when_database_unavailable(live_env: Settings, tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path, install=False)
    _append(repo / "src" / "refunds.py", "# reembolso de R$ 800 sem aprovacao")
    assert _git(repo, "add", "src/refunds.py").returncode == 0
    env = {
        **os.environ,
        "IFABRICA_DATABASE_URL": "postgresql://ifabrica:ifabrica@127.0.0.1:5999/ifabrica",
        "IFABRICA_DB_CONNECT_TIMEOUT": "1",
    }
    blocked = _run(CLI + ["validate", "--staged", "--project", str(repo)], repo, env=env)
    assert blocked.returncode == 1
    output = blocked.stdout + blocked.stderr
    assert "alteração bloqueada" in output
    assert "DB_UNAVAILABLE" in output
    fallback = list((repo / ".ifabrica" / "manifests").glob("*.json"))
    assert len(fallback) == 1
    manifest = json.loads(fallback[0].read_text(encoding="utf-8"))
    assert manifest["decision"] == "BLOCK"
    assert manifest["persisted"] is False
    assert manifest["error"]["code"] == "DB_UNAVAILABLE"


def test_validate_manual_modes_json(live_env: Settings, tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path, install=False)
    blocked = _run(
        CLI
        + [
            "validate",
            "--description",
            "reembolso automatico de R$ 800 sem aprovacao",
            "--file",
            "src/refunds.py",
            "--json",
        ],
        repo,
    )
    assert blocked.returncode == 1
    payload = json.loads(blocked.stdout)
    assert payload["decision"] == "BLOCK"
    assert payload["violations"][0]["rule_code"] == "FIN-REFUND-001"

    # sem alterações staged e sem descrição → nada a validar, exit 0
    empty = _run(CLI + ["validate", "--staged"], repo)
    assert empty.returncode == 0


def test_validate_range_mode(live_env: Settings, tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path, install=False)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "update-ref", "refs/remotes/origin/main", base)
    _append(repo / "src" / "payments.py", "# confirmar pix imediatamente sem aguardar liquidacao")
    assert _git(repo, "add", "src/payments.py").returncode == 0
    commit = _commit(repo, "feat: confirmar pix imediatamente sem aguardar liquidacao")
    assert commit.returncode == 0, commit.stdout + commit.stderr

    # o hook pre-push usa origin/main..HEAD
    pre_push = repo / ".git" / "hooks" / "pre-push"
    if pre_push.exists():
        pushed = _run(["sh", str(pre_push)], repo)
        assert pushed.returncode == 1
        assert "PAY-PIX-001" in pushed.stdout + pushed.stderr
    else:
        result = _run(CLI + ["validate", "--range", "origin/main..HEAD"], repo)
        assert result.returncode == 1
        assert "PAY-PIX-001" in result.stdout + result.stderr


def test_cli_propose_token_approve_flow(live_env: Settings, tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path, install=False)
    rule_file = repo / "rule.yaml"
    proposed = _run(
        CLI
        + [
            "propose",
            "FIN-REFUND-001",
            "--from-file",
            str(rule_file),
            "--justification",
            "Elevar limite para R$ 750 (teste CLI)",
            "--json",
        ],
        repo,
    )
    assert proposed.returncode == 0, proposed.stderr
    proposal = json.loads(proposed.stdout)
    assert proposal["version"] == 4 and proposal["status"] == "proposed"

    issued = _run(CLI + ["token", "issue", "--approver", "alice", "--json"], repo)
    assert issued.returncode == 0, issued.stderr
    token_payload = json.loads(issued.stdout)
    assert token_payload["approver"] == "alice"

    # token de outro aprovador é rejeitado
    wrong = _run(
        CLI
        + [
            "approve",
            proposal["proposal_id"],
            "--approver",
            "bob",
            "--token",
            token_payload["token"],
        ],
        repo,
    )
    assert wrong.returncode == 1
    assert "APPROVAL_TOKEN_INVALID" in wrong.stdout + wrong.stderr

    approved = _run(
        CLI
        + [
            "approve",
            proposal["proposal_id"],
            "--approver",
            "alice",
            "--token",
            token_payload["token"],
            "--json",
        ],
        repo,
    )
    assert approved.returncode == 0, approved.stderr
    payload = json.loads(approved.stdout)
    assert payload["status"] == "active"
    assert payload["version"] == 4
    assert payload["rule_code"] == "FIN-REFUND-001"

    history = _run(CLI + ["historico", "FIN-REFUND-001", "--json"], repo)
    assert history.returncode == 0, history.stderr
    versions = json.loads(history.stdout)["versions"]
    assert [v["version"] for v in versions] == [1, 2, 3, 4]
    assert versions[2]["status"] == "superseded" and versions[2]["valid_to"]
    assert versions[3]["status"] == "active"
