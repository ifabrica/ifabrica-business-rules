#!/usr/bin/env bash
# Instala os hooks pre-commit e pre-push do ifabrica em um repositório git.
# Uso: ./scripts/install-hooks.sh [caminho-do-repo] [--force]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="${1:-.}"
shift || true

cd "$ROOT"
exec uv run ifabrica install-hooks --project "$PROJECT" "$@"
