# Gate executável (git hooks)

O gate do `ifabrica-business-rules` é a barreira determinística entre uma alteração proposta e o repositório git. Ele é implementado por hooks `pre-commit` e `pre-push` que chamam o CLI `ifabrica validate`, que por sua vez consulta o servidor MCP (`validar_alteracao`). Funciona com qualquer editor, terminal ou agente de IA, sem depender de integração proprietária.

## Instalação

```bash
# a partir do repositório do ifabrica (ou de qualquer ambiente onde `ifabrica` está no PATH)
ifabrica install-hooks --project ./demo
# ou, sem instalar globalmente:
uv --project /caminho/para/ifabrica-business-rules run ifabrica install-hooks --project ./demo

# sobrescrever hooks existentes não gerenciados (faz backup)
ifabrica install-hooks --project ./demo --force
```

Comportamento de `install-hooks`:

- Resolve o diretório de hooks com `git -C <project> rev-parse --git-path hooks` (funciona com worktrees e submódulos; `--project` deve ser um repositório git).
- Grava `.git/hooks/pre-commit` e `.git/hooks/pre-push` com permissão `0755`, contendo:
  - `pre-commit`: `exec <caminho-absoluto-do-ifabrica> validate --staged`
  - `pre-push`: `exec <caminho-absoluto-do-ifabrica> validate --range origin/main..HEAD`
- O caminho do executável é resolvido no momento da instalação (`shutil.which("ifabrica")` ou o caminho do processo atual) e fica **absoluto** no hook, para funcionar em clientes git sem o `PATH` do ambiente virtual.
- O hook não repassa `"$@"`: os argumentos do git não são encaminhados; o comando é sempre o mesmo.
- Cada hook contém o marcador `# ifabrica-business-rules managed hook`. Se já existir um hook gerenciado, ele é simplesmente reescrito. Se existir um hook **não gerenciado**, a instalação falha com `INVALID_CONTENT`; com `--force`, o arquivo original é copiado para `<hook>.ifabrica.bak` antes da sobrescrita.

Exemplo de hook gerado:

```sh
#!/bin/sh
# ifabrica-business-rules managed hook (pre-commit)
# Não edite manualmente: reinstale com `ifabrica install-hooks`.
exec '/caminho/do/venv/bin/ifabrica' validate --staged
```

Requisitos no ambiente do git hook:

- O comando `ifabrica` aponta para o Python do ambiente onde as dependências estão instaladas; o servidor MCP é iniciado com o mesmo interpretador (`sys.executable -m ifabrica.mcp_server`) ou o comando de `IFABRICA_MCP_COMMAND`.
- As variáveis `IFABRICA_*` (ex.: `IFABRICA_DATABASE_URL`) precisam estar disponíveis no ambiente do git; o `.env` do diretório de trabalho é carregado pelo pydantic-settings. Em hooks, o diretório de trabalho é a raiz do repositório, então um `.env` na raiz funciona.
- O PostgreSQL precisa estar acessível; caso contrário o gate bloqueia (falha fechada).

## Comando `ifabrica validate`

```
ifabrica validate [--staged | --range A..B | --description TEXTO]
                   [--file CAMINHO]... [--domain D] [--as-of DATA]
                   [--json] [--project DIR]
```

| Opção | Descrição |
|---|---|
| `--staged` | Coleta o contexto do índice git (uso em `pre-commit`). |
| `--range A..B` | Coleta o contexto do intervalo de commits (uso em `pre-push`; ex.: `origin/main..HEAD`). Mutuamente exclusivo com `--staged`. |
| `--description`, `-d` | Descrição explícita da alteração. Em `--staged`/`--range`, sobrescreve a mensagem/mensagens coletadas do git. Sem `--staged`/`--range`, é obrigatória. |
| `--file` | Arquivo afetado (repetível; útil com `--description`). |
| `--domain` | Restringe a validação a um domínio. |
| `--as-of` | Data/hora ISO-8601 de referência para a vigência das regras. Default: agora. |
| `--json` | Emite a resposta (ou o objeto de falha) em JSON. |
| `--project`, `-p` | Raiz do repositório git (default: diretório atual). |

### Coleta de contexto

**`--staged`** (`gate/pre_commit.py`):

1. `git diff --cached --name-only` → lista de arquivos staged.
2. `git diff --cached --unified=0` → linhas adicionadas (linhas que começam com `+`, excluindo `+++`; conteúdo sem espaços nas pontas; vazias descartadas), concatenadas com `\n` e limitadas a **6000 caracteres**.
3. Título: `--description` se informado; senão o conteúdo de `.git/COMMIT_EDITMSG` (linhas iniciadas por `#` removidas); senão `"Alteração preparada para commit (sem mensagem)"`.
4. A descrição final combina, nesta ordem: título, `"Arquivos alterados: a, b, ..."` e `"Linhas adicionadas:\n..."`.
5. Se não houver arquivos, linhas adicionadas nem descrição explícita, o contexto é vazio e o gate retorna `PASS` silencioso sem chamar o MCP.

**`--range A..B`** (`gate/pre_push.py`):

1. `git diff --name-only A..B` → arquivos alterados no intervalo.
2. `git diff --unified=0 A..B` → linhas adicionadas (mesmo processamento; limite de 6000 caracteres).
3. `git log --format=%B%n A..B` → mensagens de commit do intervalo, usadas como título (ou `--description`, se fornecido).
4. Se não houver arquivos, linhas adicionadas nem mensagens, o contexto é vazio → `PASS` silencioso.
5. Se houver mudanças mas nenhuma mensagem, usa `"Alterações no intervalo <range>"`.
6. A descrição é montada com a mesma função do `pre-commit` (título, arquivos, linhas adicionadas).

**Modo manual** (`--description` com `--file` opcional): monta `ChangeContext(description, affected_files)` diretamente, sem consultar o git. `--staged` junto com `--range` é erro de contexto (`use --staged OU --range, não ambos`); sem nenhum modo, `--description` é obrigatório (`informe --staged, --range A..B ou --description`).

> Observação: o hook `pre-push` instalado usa fixamente `origin/main..HEAD`. Repositórios cuja branch base tenha outro nome, ou que ainda não tenham o remoto `origin/main`, devem ajustar o hook gerado (ou chamar `ifabrica validate --range <base>..HEAD` em um hook próprio). Falhas do git na coleta (ex.: `origin/main` inexistente) são erro de contexto e bloqueiam (fail-closed).

### Limite de 6000 caracteres

`MAX_DIFF_CHARS = 6000` em `gate/common.py`: apenas as linhas adicionadas são truncadas nesse limite. O título e a lista de arquivos não são truncados por esse mecanismo. Isso delimita o tamanho enviado ao modelo de embeddings e ao motor determinístico, mantendo o gate previsível.

## Fluxo de decisão

```
ifabrica validate ...
  │
  ├─ IFABRICA_BYPASS habilitado? ──► audita GATE_BYPASS_ATTEMPT, imprime aviso, exit 0
  │
  ├─ coleta contexto git ──► falha? ──► BLOCK + manifesto local + exit 1
  │
  ├─ contexto vazio? ──► PASS silencioso (exit 0; JSON: evaluated_rules=0)
  │
  ├─ chama validar_alteracao via MCP stdio
  │     ├─ erro de MCP/timeout ──► BLOCK + manifesto local + exit 1
  │     └─ resposta ──► renderiza decisão
  │
  ├─ manifest_id nulo (ex.: banco caiu)? ──► grava manifesto local de fallback
  │
  └─ PASS/WARN ──► exit 0 ; BLOCK ──► exit 1
```

### Tabela de decisões

| Situação | Ação do gate | Exit |
|---|---|---|
| Sem alterações/contexto vazio | PASS silencioso (sem manifest) | 0 |
| PASS (nenhuma regra violada) | `PASS`; manifesto persistido; mensagem discreta se avaliou regras | 0 |
| Aviso/conflito de baixa severidade (ou `BLOCK` rebaixado por confiança < `IFABRICA_MIN_CONFIDENCE`) | `WARN`; manifesto persistido; painel amarelo listando os avisos | 0 |
| Violação de regra `high` (severidade efetiva `BLOCK`) | `BLOCK`; manifesto persistido; painel vermelho citando regra, versão, hash e motivo | 1 |
| PostgreSQL indisponível | `validar_alteracao` retorna `BLOCK`/`DB_UNAVAILABLE`; CLI grava manifesto local de fallback | 1 |
| Servidor MCP indisponível / timeout / resposta inválida | `BLOCK` com código `MCP_UNAVAILABLE`/`MCP_TOOL_ERROR`; manifesto local | 1 |
| Erro ao coletar contexto git | `BLOCK`/`GATE_CONTEXT_ERROR`; manifesto local | 1 |
| `IFABRICA_BYPASS=1` (ou `true`/`yes`) | Permite, ignora a validação e registra `GATE_BYPASS_ATTEMPT` | 0 |

`WARN` e `PASS` retornam exit 0 (o commit/push prossegue). Somente `BLOCK` retorna exit 1.

### Saída no terminal

Em `BLOCK` (Rich `Panel` vermelho):

```
✗ ifabrica: alteração bloqueada

Regra violada:   FIN-REFUND-001 (v3, ativa desde 2026-10-01)
Conteúdo:        "Reembolsos acima de R$ 500 exigem aprovação de gerente"
Motivo:          ação proibida detectada: 'sem aprovacao'
Confiança:       0.95
Hash:            9f2c...
Manifest:        8f2c...

Para revisar a regra:  ifabrica historico FIN-REFUND-001
Para propor mudança:   ifabrica propose FIN-REFUND-001 --from-file rule.yaml
```

- Quando há múltiplas violações/avisos, cada um é exibido com o mesmo bloco de proveniência (`Regra violada`/`Aviso`).
- Se o bloqueio foi `DB_UNAVAILABLE` (sem violação de regra), o painel mostra o erro e orienta a verificar o PostgreSQL (`docker compose ps`) e o bypass explícito.
- Em `WARN`, o painel amarelo lista os avisos e termina com `Alteração liberada com avisos (exit 0).`
- Em `PASS` com regras avaliadas, imprime `✓ ifabrica: PASS — N regra(s) candidata(s) avaliada(s), nenhum conflito. Manifest: <id>`. Sem regras relacionadas, é silencioso.
- O `Manifest:` mostra o id persistido ou o caminho do manifesto local de fallback; se nem isso foi possível, `não persistido`.

### Saída JSON (`--json`)

- Sucesso/`WARN`/`BLOCK`: imprime o objeto retornado por `validar_alteracao`.
- Contexto vazio: `{"decision":"PASS","violations":[],"warnings":[],"evaluated_rules":0}`.
- Falha de contexto ou de MCP: `{"decision":"BLOCK","violations":[],"warnings":[],"manifest_id":null,"errors":[{"code":"...","message":"..."}]}`.

## Falha fechada e manifesto de fallback

O gate considera **sucesso** apenas uma resposta de `validar_alteracao` com decisão `PASS`/`WARN`. Qualquer outro caminho bloqueia:

- sem banco, `validar_alteracao` retorna `decision: "BLOCK"`, `manifest_id: null`, `errors: [{code: "DB_UNAVAILABLE", message}]`;
- falha do servidor MCP (processo ausente, crash, timeout de 90 s, resposta não-JSON) é capturada no CLI como `McpCallError`;
- erro de coleta de contexto (`git` ausente, comando git com exit != 0, `--staged` com `--range`, falta de descrição).

Quando `manifest_id` é `null` (ou o MCP falha), o CLI grava um manifesto local em `<projeto>/.ifabrica/manifests/<uuid>.json`:

```json
{
  "id": "<uuid>",
  "decision": "BLOCK",
  "persisted": false,
  "created_at": "2026-12-19T20:00:00+00:00",
  "error": { "code": "DB_UNAVAILABLE", "message": "não foi possível conectar ao PostgreSQL: ..." },
  "query_hash": null,
  "context": {
    "kind": "validation",
    "description": "...",
    "affected_files": ["src/refunds.py"],
    "domain": null,
    "as_of": null
  },
  "rules_used": []
}
```

- O diretório `.ifabrica/` é ignorado pelo `.gitignore` do projeto e deve ser ignorado nos repositórios que usam o gate (ou tratado como artefato local). Se não for possível gravar o arquivo, o painel exibe `não persistido`.
- Para erro de coleta de contexto, o manifesto é gerado com `error.code = "GATE_CONTEXT_ERROR"` e a descrição/arquivos disponíveis até o momento.

## Bypass auditado (`IFABRICA_BYPASS`)

- Valores habilitados (case-insensitive, com trim): `1`, `true`, `yes`. Qualquer outro valor (ou ausente) mantém o gate ativo.
- O bypass é verificado **antes** da coleta de contexto e da chamada MCP: funciona inclusive com o banco fora do ar.
- Ao ser acionado:
  1. Registra um evento de auditoria com `entity = "gate"`, `action = "GATE_BYPASS_ATTEMPT"`, `actor =` nome configurado no git (`user.name`, com fallback `USER`/`USERNAME`/`unknown`) e payload `{mode: "staged"|"range"|"manual", range, project}`.
  2. Tenta gravar em `rule_audit_log` no PostgreSQL (conexão própria; nunca levanta exceção).
  3. Se o banco estiver indisponível, grava uma linha JSON em `<projeto>/.ifabrica/audit.log`:
     ```json
     {"occurred_at":"2026-12-19T20:00:00+00:00","entity":"gate","action":"GATE_BYPASS_ATTEMPT","actor":"dev","payload":{"mode":"staged","range":null,"project":"/tmp/demo"}}
     ```
  4. Exibe: `⚠ ifabrica: IFABRICA_BYPASS ativo — validação ignorada. Evento GATE_BYPASS_ATTEMPT auditado em: <onde>`.
  5. Retorna exit 0 (commit/push liberado).
- Se nem o banco nem o arquivo puderem ser gravados, o aviso indica `nenhum (falha ao gravar auditoria)` e ainda libera com exit 0 — o bypass é uma decisão explícita do operador; a tentativa de auditoria é feita sempre.

Exemplo:

```bash
IFABRICA_BYPASS=1 git commit -m "feat: reembolso automatico de R$ 800 sem aprovacao"
```

## Exemplos práticos

Violação (bloqueia):

```bash
# projeto-exemplo copiado para /tmp/ifabrica-demo, com hooks instalados
printf '\n# reembolso automatico de R$ 800 sem aprovacao de gerente\n' >> src/refunds.py
git add src/refunds.py
git commit -m "feat: reembolso automatico de R$ 800 sem aprovacao de gerente"
# → BLOCK, citando FIN-REFUND-001 v3 e hash; exit 1
```

Alteração compatível (passa):

```bash
# descrição contém o controle obrigatório "aprovacao de gerente", então a regra não é violada
git commit -m "feat: reembolso de R$ 800 com aprovacao de gerente"
```

Validação manual sem git:

```bash
ifabrica validate --description "reembolso automatico de R$ 800 sem aprovacao de gerente" --json
ifabrica validate --description "..." --domain financeiro --as-of 2026-02-01T00:00:00Z
```

Validação de intervalo:

```bash
ifabrica validate --range origin/main..HEAD --json
```

## Testes cobertos

- `tests/unit/test_gate_and_hooks.py`: coleta de contexto, `added_lines`, marcador de hook, backup com `--force`, renderização.
- `tests/integration/test_gate_cli.py`: commit bloqueado citando versão/hash, commit liberado, bypass auditado no banco, bypass com banco indisponível gravando `.ifabrica/audit.log`, manifesto de fallback, falha de contexto.
- Os testes de integração desligam embeddings (`IFABRICA_EMBEDDING_PROVIDER=disabled`) e usam o PostgreSQL do compose em `localhost:5433`.
