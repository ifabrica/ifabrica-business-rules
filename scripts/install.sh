#!/usr/bin/env bash
# Instalação assistida do ifabrica-business-rules em um checkout local.
# Uso: ./scripts/install.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

command -v docker >/dev/null 2>&1 || { echo "✗ docker não encontrado no PATH"; exit 1; }
command -v uv >/dev/null 2>&1 || { echo "✗ uv não encontrado no PATH (instale em https://docs.astral.sh/uv/)"; exit 1; }

if [ ! -f .env ]; then
  cp .env.example .env
  echo "✓ .env criado a partir de .env.example"
fi

echo "→ Subindo PostgreSQL + Neo4j (docker compose up -d)..."
docker compose up -d

echo "→ Aguardando PostgreSQL ficar saudável..."
for _ in $(seq 1 60); do
  status="$(docker inspect --format '{{.State.Health.Status}}' ifabrica-postgres 2>/dev/null || echo starting)"
  [ "$status" = "healthy" ] && break
  sleep 2
done
[ "${status:-}" = "healthy" ] || { echo "✗ PostgreSQL não ficou saudável a tempo"; exit 1; }

echo "→ Instalando dependências Python (uv sync --extra dev)..."
uv sync --extra dev

echo "→ Aplicando migrações..."
uv run ifabrica db migrate

echo "→ Carregando regras do projeto-exemplo..."
uv run ifabrica db seed examples/ecommerce-demo/rules

echo
echo "✓ Pronto! Experimente:"
echo "  uv run ifabrica consultar_regras --query \"reembolso\""
echo "  uv run ifabrica historico FIN-REFUND-001"
echo "  uv run ifabrica-business-rules-mcp   # servidor MCP em stdio"
