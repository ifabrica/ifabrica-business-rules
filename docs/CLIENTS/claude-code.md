# Claude Code

Integração do servidor MCP `ifabrica-business-rules` com o **Claude Code** (CLI/IDE) + gate via git hooks.

> Referências oficiais: [Connect Claude Code to tools via MCP](https://code.claude.com/docs/en/mcp) e [Settings / permissions](https://code.claude.com/docs/en/settings).

## Pré-requisitos

1. O repositório do `ifabrica-business-rules` clonado localmente (ex.: `/caminho/do/repo`) com as dependências sincronizadas:
   ```bash
   cd /caminho/do/repo
   uv sync --extra dev
   ```
2. PostgreSQL do compose no ar, migrado e com o seed carregado:
   ```bash
   cp .env.example .env
   docker compose up -d
   uv run ifabrica db migrate
   uv run ifabrica db seed examples/ecommerce-demo/rules
   ```
3. `uvx` disponível no `PATH` (ou use o caminho absoluto — veja a dica abaixo).

> **Dica para apps gráficos no macOS/Linux**: processos iniciados pelo editor podem não enxergar `~/.local/bin` no `PATH`. Use caminhos absolutos no `command`/`args`, por exemplo `/Users/<voce>/.local/bin/uvx` (verifique com `which uvx`), ou aponte para o executável do venv: `command: "/caminho/do/repo/.venv/bin/ifabrica-business-rules-mcp"`.

## 1. Conectar o servidor MCP

### Opção A — comando `claude mcp add` (rápido)

```bash
claude mcp add ifabrica-business-rules \
  --transport stdio \
  --scope project \
  --env IFABRICA_DATABASE_URL=postgresql://ifabrica:ifabrica@localhost:5433/ifabrica \
  -- uvx --from /caminho/do/repo ifabrica-business-rules-mcp
```

Isso grava a configuração no `.mcp.json` do projeto (com `--scope project`, compartilhável com o time). Sem `--scope`, o escopo é `local` (apenas você, neste projeto).

### Opção B — `.mcp.json` na raiz do projeto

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

- `IFABRICA_EMBEDDING_PROVIDER=disabled`: sobe mais rápido e evita download do modelo; a consulta opera em modo lexical (BM25) e registra `embedding_unavailable: true`. Para busca híbrida real, remova essa linha — o FastEmbed baixa o modelo `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` no primeiro uso e o mantém em cache.
- Se preferir não usar `uvx`, troque `command`/`args` por `"/caminho/do/repo/.venv/bin/ifabrica-business-rules-mcp"` (sem `args`), ou `"uv"` com `["--project", "/caminho/do/repo", "run", "ifabrica-business-rules-mcp"]`.
- `uvx --from /caminho/do/repo ...` resolve o projeto local sem publicar no PyPI.

### Verificar a conexão

```bash
claude mcp list                    # mostra o status (ex.: ✔ Connected)
claude mcp get ifabrica-business-rules
```

Dentro de uma sessão do Claude Code, digite `/mcp` para ver o servidor e as 8 ferramentas (`consultar_regras`, `validar_alteracao`, `propor_regra`, `aprovar_regra`, `rejeitar_regra`, `historico_regra`, `impacto_regra`, `diff_regras`). Na primeira vez que um `.mcp.json` de projeto é usado, o Claude Code pede aprovação do servidor no diálogo de confiança do workspace.

## 2. Restringir as ferramentas de escrita (recomendado)

O agente não deve conseguir aprovar/rejeitar regras. Há duas camadas complementares:

**a) Permissões do Claude Code** em `.claude/settings.json`:

```json
{
  "permissions": {
    "allow": [
      "mcp__ifabrica-business-rules__consultar_regras",
      "mcp__ifabrica-business-rules__validar_alteracao",
      "mcp__ifabrica-business-rules__historico_regra",
      "mcp__ifabrica-business-rules__diff_regras",
      "mcp__ifabrica-business-rules__impacto_regra"
    ],
    "deny": [
      "mcp__ifabrica-business-rules__aprovar_regra",
      "mcp__ifabrica-business-rules__rejeitar_regra"
    ]
  }
}
```

- As regras `allow` evitam confirmações repetitivas para leitura/validação.
- Negar `aprovar_regra`/`rejeitar_regra` impede o uso dessas ferramentas pelo Claude Code; `propor_regra` pode ser permitido se o fluxo do time previr que o agente proponha regras (a ativação continua exigindo token humano).
- Em time com política mais rígida, negue também `propor_regra` ou configure `IFABRICA_MCP_READONLY=true` no `env` do `.mcp.json` — nesse modo o servidor bloqueia todas as ferramentas W com `BLOCK_NOT_PERMITTED`, mesmo que o cliente tente chamá-las.

**b) Token de aprovação fora do canal do modelo.** O token é emitido no terminal do humano e nunca deve ser colado no chat:

```bash
# terminal do aprovador
ifabrica token issue --approver alice
ifabrica approve <PROPOSAL_ID> --approver alice --token <TOKEN>
```

O Claude Code não tem acesso ao comando `token issue` (não é ferramenta MCP) nem deve receber o token em prompts, arquivos ou variáveis visíveis ao agente. O MCP só recebe o token no momento da chamada `aprovar_regra`, feita pelo CLI ou por um humano.

## 3. Instalar o gate nos hooks git do projeto

O gate é independente do Claude Code e protege contra commits feitos por qualquer agente/terminal:

```bash
# no repositório onde as regras devem valer (ex.: seu projeto ou examples/ecommerce-demo)
ifabrica install-hooks --project /caminho/do/projeto
```

Isso instala `.git/hooks/pre-commit` (`ifabrica validate --staged`) e `.git/hooks/pre-push` (`ifabrica validate --range origin/main..HEAD`). Veja [GATE.md](../GATE.md) para detalhes, incluindo a ajuste do range do `pre-push` se a branch base não for `main`/`origin`.

Fluxo recomendado no Claude Code: peça ao agente para validar antes de commitar (ferramenta `validar_alteracao`) e mantenha os hooks instalados como rede de segurança — se o agente tentar commitar algo que viole uma regra, o `git commit` é bloqueado citando versão e hash.

## 4. Exemplos de prompts

**Consulta temporal:**

```
Use a ferramenta consultar_regras do servidor ifabrica-business-rules para
listar as regras de reembolso vigentes em 2026-06-01 e cite código, versão e hash.
```

**Validação antes de alterar:**

```
Antes de editar src/refunds.py, valide a alteração "reembolso automático de
R$ 800 sem aprovação de gerente" com validar_alteracao, incluindo o arquivo
src/refunds.py. Se a decisão for BLOCK, não faça o commit; mostre a regra
violada, versão e hash e proponha uma alternativa compatível.
```

Resposta esperada no caso de bloqueio: `decision: "BLOCK"`, `violations[0].rule_code = "FIN-REFUND-001"`, `version: 3`, `content_hash` e `manifest_id`.

**Histórico e diff:**

```
Mostre o histórico de FIN-REFUND-001 (historico_regra) e as diferenças entre
a v2 e a v3 (diff_regras). Explique o que mudou na condição de valor.
```

**Proposta (sem aprovação pelo agente):**

```
Use propor_regra para propor uma nova versão da FIN-REFUND-001 com limite de
R$ 750, justificativa "decisão da diretoria". Não tente aprovar: informe o
proposal_id para eu aprovar no terminal.
```

## 5. Solução de problemas

| Sintoma | Causa provável | Ação |
|---|---|---|
| `✘ Failed to connect` em `claude mcp list` | `uvx`/Python fora do `PATH` do app ou caminho do repo errado | Use caminho absoluto do `uvx` ou do binário do `.venv`; teste o comando manualmente: `uvx --from /caminho/do/repo ifabrica-business-rules-mcp` (deve ficar aguardando em stdio). |
| Ferramenta retorna `DB_UNAVAILABLE` | PostgreSQL parado ou URL errada | `docker compose ps`, `docker compose up -d`, confira `IFABRICA_DATABASE_URL`. |
| `consultar_regras` volta com `retrieval_mode: "lexical"` | Embeddings desligados/indisponíveis | Espere-se com `disabled`; para modo híbrido remova `IFABRICA_EMBEDDING_PROVIDER=disabled` e garanta rede/cache do modelo. |
| `propor_regra` retorna `BLOCK_NOT_PERMITTED` | `IFABRICA_MCP_READONLY=true` no `env` | Remova a variável se quiser permitir propostas pelo agente (a aprovação continua exigindo token). |
| Commit não é bloqueado | Hooks não instalados ou `IFABRICA_BYPASS` no ambiente | Rode `ifabrica install-hooks --project .` e confira `echo $IFABRICA_BYPASS`. |
| `aprovar_regra` retorna `APPROVAL_TOKEN_INVALID` | Token expirado, já usado ou `approver` diferente | Emita novo token com `ifabrica token issue --approver <mesmo-nome>`. |

Configuração completa das variáveis: [.env.example](../../.env.example) e [ARCHITECTURE.md](../ARCHITECTURE.md).
