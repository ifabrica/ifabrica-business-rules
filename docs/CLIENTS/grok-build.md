# Grok Build

Integração do servidor MCP `ifabrica-business-rules` com o **Grok Build** (Agents Window / desktop e Terminal UI) + gate via git hooks.

> Referência oficial: [Model context protocol (MCP) — Grok Build](https://docs.x.ai/build/agents-window/mcp). O Grok Build usa `mcp.json` no Agents Window e `[mcp_servers]` no `config.toml` do Terminal UI; o Terminal UI também lê `.cursor/mcp.json` para compatibilidade.

## Pré-requisitos

1. O repositório do `ifabrica-business-rules` clonado localmente (ex.: `/caminho/do/repo`) com `uv sync --extra dev`.
2. PostgreSQL do compose no ar, migrado e com seed:
   ```bash
   cp .env.example .env
   docker compose up -d
   uv run ifabrica db migrate
   uv run ifabrica db seed examples/ecommerce-demo/rules
   ```
3. `uvx` no `PATH` do Grok Build. Em apps gráficos no macOS/Linux, use o caminho absoluto (`which uvx`, ex.: `/Users/<voce>/.local/bin/uvx`), pois o `PATH` do shell pode não ser herdado.

## 1. Conectar o servidor MCP

### Opção A — configuração do projeto (`.cursor/mcp.json`)

O Agents Window configura servidores em `mcp.json` e lê o arquivo de projeto `.cursor/mcp.json` na raiz do workspace. Crie o arquivo:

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

Use o mesmo objeto `mcpServers` em `~/.cursor/mcp.json` para valer em todos os projetos do editor/TUI. (Agentes hospedados na nuvem não leem `~/.cursor/mcp.json`; para eles, use servidores configurados no app web ou um servidor HTTP — veja abaixo.)

### Campos aceitos para servidores stdio

| Campo | Obrigatório | Descrição |
|---|---|---|
| `type` | sim (stdio) | `"stdio"` |
| `command` | sim | Executável no `PATH` ou caminho completo (`uvx`, `uv`, binário do venv) |
| `args` | não | Argumentos do comando |
| `env` | não | Variáveis de ambiente do servidor |
| `envFile` | não | Caminho de arquivo `.env` adicional (somente stdio) |

- **Sem `uvx`**: `"command": "/caminho/do/repo/.venv/bin/ifabrica-business-rules-mcp"` (sem `args`).
- **Com `uv`**: `"command": "uv"`, `"args": ["--project", "/caminho/do/repo", "run", "ifabrica-business-rules-mcp"]`.
- **Interpolação de configuração** suportada pelo Grok Build: `${env:NOME}`, `${userHome}`, `${workspaceFolder}`. Exemplo com `envFile`:
  ```json
  {
    "mcpServers": {
      "ifabrica-business-rules": {
        "type": "stdio",
        "command": "uvx",
        "args": ["--from", "/caminho/do/repo", "ifabrica-business-rules-mcp"],
        "envFile": "${workspaceFolder}/.env"
      }
    }
  }
  ```
- `IFABRICA_EMBEDDING_PROVIDER=disabled` acelera a inicialização e evita download do modelo ONNX; a busca fica lexical (`retrieval_mode: "lexical"`, `embedding_unavailable: true`). Para busca híbrida real, remova a variável — o FastEmbed baixa `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` no primeiro uso e o mantém em cache.
- Também é possível usar o servidor em **HTTP**: suba `ifabrica-business-rules-mcp --transport http --host 127.0.0.1 --port 8765` e registre `{ "url": "http://127.0.0.1:8765/mcp" }` no `mcpServers`.

### Habilitar e verificar (Agents Window)

1. Abra **Customize** na barra lateral e confirme que `ifabrica-business-rules` está listado e habilitado (o toggle liga/desliga o servidor).
2. Em uma conversa, o Grok Build usa automaticamente as ferramentas MCP de **Available Tools** quando relevantes; por padrão pede aprovação antes de executar uma chamada MCP — clique na seta ao lado do nome para ver os argumentos e em **Run** para executar.
3. As 8 ferramentas disponíveis: `consultar_regras`, `validar_alteracao`, `propor_regra`, `aprovar_regra`, `rejeitar_regra`, `historico_regra`, `impacto_regra`, `diff_regras`.

### Terminal UI

No Terminal UI, a configuração fica em `[mcp_servers]` no `config.toml` e pode ser gerenciada com `grok mcp add`. O Terminal UI também lê `.cursor/mcp.json` — então, ao configurar o servidor no Agents Window (arquivo de projeto ou global), ele é reconhecido da mesma forma no TUI. Consulte `grok mcp --help` na sua versão para os campos exatos do `config.toml`.

### Logs e diagnóstico

- Painel **Output** (`Cmd+Shift+U` no macOS / `Ctrl+Shift+U` no Linux/Windows) → selecione **MCP Logs** no dropdown. Os logs mostram inicialização do servidor, chamadas de ferramentas, erros e mensagens de crash.
- Se o servidor falhar, o Grok Build mostra erro na conversa, marca a chamada como falha e mantém os demais servidores funcionando; o servidor pode ser desabilitado temporariamente pelo toggle em **Customize**.

## 2. Restringir as ferramentas de escrita (recomendado)

- Para uso somente consulta/validação, inclua `"IFABRICA_MCP_READONLY": "true"` no `env` do servidor: `propor_regra`, `aprovar_regra` e `rejeitar_regra` passam a retornar `BLOCK_NOT_PERMITTED`; `consultar_regras` não persiste manifesto (`manifest_persisted: false`).
- Se o fluxo previr que o agente proponha regras (`propor_regra`), mantenha o servidor gravável, mas **nunca** entregue token de aprovação ao agente (nem em prompts, arquivos do workspace ou `env` do servidor MCP). A aprovação é um ato humano no terminal:

```bash
ifabrica token issue --approver alice
ifabrica approve <PROPOSAL_ID> --approver alice --token <TOKEN>
```

- Em ambientes corporativos, as políticas de MCP do Grok Build (allowlist de comandos/ferramentas) podem complementar essas restrições; a garantia do lado do servidor é o token humano de uso único e o modo somente leitura.

## 3. Instalar o gate nos hooks git

O gate usa os hooks nativos do git e vale para commits feitos pelo Grok Build ou por qualquer outro terminal/editor:

```bash
# no repositório onde as regras devem valer
ifabrica install-hooks --project /caminho/do/projeto
```

- Hook `pre-commit` → `ifabrica validate --staged`
- Hook `pre-push` → `ifabrica validate --range origin/main..HEAD`

Com os hooks instalados, um commit que viole uma regra ativa é bloqueado citando código, versão, hash e manifesto. Veja [GATE.md](../GATE.md) para decisões, exit codes, bypass auditado (`IFABRICA_BYPASS=1`) e ajuste do range do `pre-push` (caso a base não seja `origin/main`).

## 4. Exemplos de prompts

**Consulta temporal:**

```
Chame consultar_regras com query "reembolso" e as_of "2026-06-01" e mostre
código, versão, hash e vigência das regras retornadas.
```

**Validação antes da alteração:**

```
Antes de commitar mudanças em src/refunds.py, use validar_alteracao com
description "reembolso automático de R$ 800 sem aprovação de gerente" e
affected_files ["src/refunds.py"]. Se a decisão for BLOCK, não commite; exiba
a regra violada, a versão e o content_hash.
```

Resultado esperado para a violação: `decision: "BLOCK"`, `violations[0].rule_code = "FIN-REFUND-001"`, `version: 3`, `content_hash` e `manifest_id`.

**Histórico, diff e impacto:**

```
Use historico_regra para FIN-REFUND-001, diff_regras entre v2 e v3 e
impacto_regra com depth 2. Resuma o que mudou e o que depende dessa regra.
```

**Proposta sem autoaprovação:**

```
Use propor_regra para propor FIN-REFUND-001 com limite de R$ 750 e justificativa
"decisão da diretoria". Não tente aprovar nem rejeitar; informe o proposal_id
para aprovação humana no terminal.
```

## 5. Solução de problemas

| Sintoma | Causa provável | Ação |
|---|---|---|
| Servidor não conecta / erro no MCP Logs | `type` ausente, JSON inválido, `uvx` fora do `PATH` ou caminho do repo errado | Confira `"type": "stdio"`; teste `uvx --from /caminho/do/repo ifabrica-business-rules-mcp` no terminal e use caminho absoluto do `uvx`/venv. |
| Ferramenta retorna `DB_UNAVAILABLE` | PostgreSQL parado ou `IFABRICA_DATABASE_URL` errada | `docker compose ps`, `docker compose up -d`, revise `env`/`envFile`. |
| `retrieval_mode: "lexical"` | Embeddings desligados/indisponíveis | Esperado com `disabled`; remova a variável e permita o download/cache do modelo para modo híbrido. |
| `propor_regra` retorna `BLOCK_NOT_PERMITTED` | `IFABRICA_MCP_READONLY=true` | Remova a variável se quiser permitir propostas; a aprovação continua exigindo token. |
| Commit não bloqueado | Hooks não instalados ou `IFABRICA_BYPASS` ativo | `ifabrica install-hooks --project .`; revise o ambiente. |
| `APPROVAL_TOKEN_INVALID` | Token expirado, já usado ou `approver` diferente | Emita novo token com `ifabrica token issue --approver <mesmo-nome>`. |

Referências: [.env.example](../../.env.example), [MCP_CONTRACT.md](../MCP_CONTRACT.md), [GATE.md](../GATE.md).
