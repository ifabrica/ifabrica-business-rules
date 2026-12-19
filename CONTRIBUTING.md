# Contribuindo

Obrigado pelo interesse em contribuir com o `ifabrica-business-rules`!

## Licença e DCO

- Todo código é licenciado sob **MIT**.
- Dependências novas devem ser **MIT, Apache-2.0 ou BSD** (o CI bloqueia AGPL/SSPL/GPL no núcleo).
- Todo commit deve conter o **Developer Certificate of Origin** (DCO):

```bash
git commit -s -m "feat(retrieval): adiciona reranker opcional"
```

## Fluxo

1. Abra uma issue descrevendo o problema ou proposta (mudanças arquiteturais exigem uma nova ADR em `docs/ADR/`).
2. Crie uma branch a partir de `main`.
3. Use **Conventional Commits** (`feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `ci`).
4. Garanta que os checks locais passam:

```bash
uv sync --extra dev
uv run ruff check .
uv run mypy src
docker compose up -d postgres
uv run ifabrica db migrate
uv run pytest
```

## Checklist de PR

- [ ] Testes unitários e/ou de integração cobrindo a mudança
- [ ] `ruff` e `mypy` sem erros
- [ ] Documentação atualizada (`README.md`, `docs/`, docstrings de tools MCP)
- [ ] Manifestos continuam citando `rule_code`, `version` e `content_hash`
- [ ] Nenhuma nova dependência com licença incompatível
- [ ] Commits assinados com `-s` (DCO)
