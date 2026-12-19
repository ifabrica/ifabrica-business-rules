# Cursor

Integração do servidor MCP `ifabrica-business-rules` com o **Cursor** (modo Agent/Chat) + gate via git hooks.

> Referências oficiais: [Cursor MCP](https://cursor.com/docs/context/mcp) e [MCP no Cursor (docs)](https://docs.cursor.com/context/model-context-protocol).

## Pré-requisitos

1. O repositório do `ifabrica-business-rules` clonado localmente (ex.: `/caminho/do/repo`) com `uv sync --extra dev`.
2. PostgreSQL do compose no ar, migrado e com seed:
   ```bash
   cp .env.example .env
   docker compose up -d
   uv run ifabrica db migrate
   uv run ifabrica db seed examples/ecommerce-demo/rules
   ```
3. `uvx` no `PATH` do Cursor. Em apps gráficos no macOS/Linux, prefira o caminho absoluto (`which uvx`, ex.: `/Users/<voce>/.local/bin/uvx`) porque o `PATH` do shell pode não ser herdado.

## 1. Conectar o servidor MCP

### Opção A — configuração do projeto (`.cursor/mcp.json`)

Crie `.cursor/mcp.json` na raiz do projeto onde as regras serão consultadas:

```json
{
  "mcpServers": {
    "ifabrica-business-rules": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "/caminho/do/repo", "ifabrica-business-rules-mcp"],
      "env": {
        "IFABRICA_DATABASE_URL": "postgresql://ifabrica:ifabrica@localhost:5433/ifabrica",
        "IFABRICA_EMBEDDING_PROVIDER": "disabled"
      }
    }
  }
}
```

### Opção B — configuração global (`~/.cursor/mcp.json`)

Use o mesmo objeto `mcpServers` em `~/.cursor/mcp.json` para disponibilizar o servidor em todos os projetos.

### Alternativas de comando

- Sem `uvx`: `"command": "/caminho/do/repo/.venv/bin/ifabrica-business-rules-mcp"` (sem `args`).
- Com `uv`: `"command": "uv"`, `"args": ["--project", "/caminho/do/repo", "run", "ifabrica-business-rules-mcp"]`.
- `IFABRICA_EMBEDDING_PROVIDER=disabled` acelera a inicialização e evita o download do modelo ONNX; a busca opera em modo lexical (`retrieval_mode: "lexical"`, `embedding_unavailable: true`). Para busca híbrida real, remova essa variável — o modelo `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` é baixado no primeiro uso e cacheado.
- O Cursor também suporta `"envFile"` para carregar variáveis de um arquivo (ex.: `"envFile": "/caminho/do/repo/.env"`). Evite apontar para arquivos com segredos que não deveriam chegar ao servidor.

### Habilitar e verificar

1. Abra **Cursor Settings → MCP** (ou **Tools & Integrations → MCP**; a nomenclatura varia por versão).
2. O servidor `ifabrica-business-rules` deve aparecer na lista; habilite-o e aguarde o indicador verde de conectado. Se necessário, use o botão de recarregar/reconectar.
3. Em **Agent** (modo agente), as 8 ferramentas ficam disponíveis: `consultar_regras`, `validar_alteracao`, `propor_regra`, `aprovar_regra`, `rejeitar_regra`, `historico_regra`, `impacto_regra`, `diff_regras`.

## 2. Restringir as ferramentas de escrita (recomendado)

O Cursor executa ferramentas MCP no modo Agent (com pedido de confirmação, dependendo das configurações de auto-run). Além disso, o servidor oferece um bloqueio forte:

- Configure `"IFABRICA_MCP_READONLY": "true"` no `env` do servidor se o time só precisa de consulta/validação. Nesse modo, `propor_regra`, `aprovar_regra` e `rejeitar_regra` retornam `BLOCK_NOT_PERMITTED`; `consultar_regras` não persiste manifesto (`manifest_persisted: false`).
- Se o fluxo previr que o agente proponha regras (`propor_regra`), mantenha o servidor gravável, mas **nunca** forneça token de aprovação ao agente. A aprovação é feita pelo humano no terminal:

```bash
ifabrica token issue --approver alice
ifabrica approve <PROPOSAL_ID> --approver alice --token <TOKEN>
```

- Em **Cursor Settings → MCP**, desative/negue ferramentas que não devem ser usadas pelo agente (por exemplo, `aprovar_regra`/`rejeitar_regra`), se a sua versão oferecer controle por ferramenta.

## 3. Instalar o gate nos hooks git

O Cursor não executa git hooks por conta própria; o gate usa os hooks nativos do git, válidos para commits feitos pelo Agent, pelo terminal ou por qualquer outro cliente:

```bash
# no repositório onde as regras devem valer
ifabrica install-hooks --project /caminho/do/projeto
```

- Hook `pre-commit` → `ifabrica validate --staged`
- Hook `pre-push` → `ifabrica validate --range origin/main..HEAD`

Com os hooks instalados, um `git commit` feito pelo agente que viole uma regra ativa é bloqueado citando código, versão, hash e manifesto. Veja [GATE.md](../GATE.md) para o comportamento completo, bypass auditado (`IFABRICA_BYPASS=1`) e ajuste do range do `pre-push`.

Fluxo recomendado: peça ao agente para chamar `validar_alteracao` antes de commitar e mantenha os hooks como garantia. Se o agente ignorar o MCP e commitar direto, o hook bloqueia.

## 4. Exemplos de prompts no Agent

**Consulta temporal:**

```
Use consultar_regras ("ifabrica-business-rules") para buscar regras de reembolso
vigentes em 2026-06-01 e liste código, versão, hash e vigência.
```

**Validação antes da mudança:**

```
Antes de commitar a alteração em src/refunds.py, chame validar_alteracao com a
descrição "reembolso automático de R$ 800 sem aprovação de gerente" e
affected_files ["src/refunds.py"]. Se a decisão for BLOCK, não commite e mostre a
regra violada, versão e hash.
```

Resultado esperado no cenário de violação: `decision: "BLOCK"`, regra `FIN-REFUND-001` v3, `content_hash` e `manifest_id`.

**Histórico e diff:**

```
Consulte historico_regra de FIN-REFUND-001 e diff_regras entre v2 e v3.
Resuma a mudança de limite e de exigência de aprovação.
```

**Proposta sem autoaprovação:**

```
Chame propor_regra para uma nova versão de FIN-REFUND-001 com limite de R$ 750
e justificativa "decisão da diretoria". Não tente aprovar; devolva o proposal_id.
```

## 5. Solução de problemas

| Sintoma | Causa provável | Ação |
|---|---|---|
| Servidor não aparece ou fica vermelho | JSON inválido, `uvx` fora do `PATH` ou repo inexistente | Valide o JSON; teste `uvx --from /caminho/do/repo ifabrica-business-rules-mcp` no terminal; use caminhos absolutos. |
| Ferramenta retorna `DB_UNAVAILABLE` | PostgreSQL parado/URL errada | `docker compose ps`; ajuste `IFABRICA_DATABASE_URL`. |
| `retrieval_mode: "lexical"` | Embeddings desligados/indisponíveis | Comportamento esperado com `disabled`; remova a variável para modo híbrido e garanta acesso ao cache/download do modelo. |
| Agente recebe `BLOCK_NOT_PERMITTED` em `propor_regra` | `IFABRICA_MCP_READONLY=true` | Remova se quiser permitir propostas; aprovação continua exigindo token humano. |
| Commit do agente não foi bloqueado | Hooks ausentes ou `IFABRICA_BYPASS` ativo | `ifabrica install-hooks --project .`; verifique `IFABRICA_BYPASS` no ambiente. |
| `APPROVAL_TOKEN_INVALID` | Token expirado, já consumido ou `approver` divergente | Emita novo token com o mesmo `--approver`. |

Referências: [.env.example](../../.env.example), [MCP_CONTRACT.md](../MCP_CONTRACT.md), [GATE.md](../GATE.md).
