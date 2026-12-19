# Contrato MCP

> Servidor `ifabrica-business-rules` (FastMCP). Transporte padrão: **stdio**; HTTP opcional via `ifabrica-business-rules-mcp --transport http --host 127.0.0.1 --port 8765` (ou `IFABRICA_MCP_TRANSPORT=http`).

## Convenções gerais

- **Nomes**: todas as ferramentas usam `snake_case` em português.
- **Entrada**: objeto JSON com os campos listados; campos opcionais têm default indicado.
- **Saída**: objeto JSON estruturado (também disponível como `structuredContent`). Datas/horas em ISO-8601 UTC (`2026-10-01T00:00:00+00:00`); `valid_to` pode ser `null`.
- **Erros de negócio**: a ferramenta retorna erro MCP cujo texto é `"CODIGO: mensagem"` (ex.: `RULE_NOT_FOUND: regra não encontrada: FIN-999`). O CLI faz o parse desse formato e exibe o código.
- **Anotações**: ferramentas R têm `readOnlyHint: true`, `destructiveHint: false`, `openWorldHint: false`; ferramentas W têm `readOnlyHint: false`, `destructiveHint: false`, `idempotentHint: false`, `openWorldHint: false`.
- **Proveniência**: todo item de regra em resultados cita `code`/`rule_code`, `version` e `content_hash` (SHA-256).
- **Chamadas W** são bloqueadas com `BLOCK_NOT_PERMITTED` quando `IFABRICA_MCP_READONLY=true`.
- **Instruções do servidor**: filtro temporal antes do ranking; nunca retornar regra fora da vigência; validar é fail-closed; o agente nunca aprova sozinho (token humano fora do canal do modelo).

### Códigos de erro padronizados

| Código | Quando ocorre |
|---|---|
| `BLOCK_NOT_PERMITTED` | Ferramenta W chamada com `IFABRICA_MCP_READONLY=true` |
| `VALIDATION_REQUIRED` | Reservado para validações obrigatórias de governança (não emitido pelas tools na v1) |
| `RULE_NOT_FOUND` | `rule_code` inexistente (`historico_regra`, `impacto_regra`) |
| `VERSION_NOT_FOUND` | Uma das versões não existe (`diff_regras`) |
| `APPROVAL_TOKEN_INVALID` | Token ausente, desconhecido, já usado, expirado ou de outro `approver` |
| `PROPOSAL_NOT_FOUND` | `proposal_id` inexistente ou inválido |
| `DB_UNAVAILABLE` | PostgreSQL inacessível/perdido (em `validar_alteracao` vira `BLOCK` na resposta) |
| `GRAPH_UNAVAILABLE` | Neo4j inacessível ou consulta ao grafo falhou |
| `EMBEDDING_UNAVAILABLE` | Provider de embeddings indisponível; nas tools de busca é absorvido como degradação lexical (`embedding_unavailable: true`) |
| `INVALID_CONTENT` | Entrada inválida (schema, campos vazios, datas, identificadores, domínio divergente) |
| `CONFLICT_DETECTED` | Proposta já resolvida, já existe proposta pendente para a regra, ou versão não está mais no estado esperado |
| `GATE_BYPASS_ATTEMPT` | Ação de auditoria do gate (não é erro de ferramenta MCP) |

Erros do cliente/transporte não são códigos do domínio: o CLI usa `MCP_UNAVAILABLE` (falha/timeout ao falar com o servidor), `MCP_TOOL_ERROR` (resposta não-JSON/inesperada) e `GATE_CONTEXT_ERROR` (falha ao coletar contexto git), tratados como falha fechada pelo gate.

## Resumo das ferramentas

| Ferramenta | Tipo | Entrada | Saída principal |
|---|---|---|---|
| [`consultar_regras`](#consultar_regras) | R | `query, domain?, as_of?, limit=5` | `rules[]`, `manifest_id`, `manifest_persisted`, `retrieval_mode`, `embedding_unavailable` |
| [`validar_alteracao`](#validar_alteracao) | R* | `description, affected_files?, domain?, as_of?` | `decision`, `violations[]`, `warnings[]`, `manifest_id`, `retrieval_mode`, `embedding_unavailable`, `evaluated_rules` |
| [`propor_regra`](#propor_regra) | W | `rule_code, domain, content, natural_language, justification, source_ref?` | `proposal_id`, `status`, `rule_code`, `version`, `content_hash`, `embedding_stored` |
| [`aprovar_regra`](#aprovar_regra) | W | `proposal_id, approver, token` | `proposal_id`, `rule_code`, `version`, `status`, `content_hash` |
| [`rejeitar_regra`](#rejeitar_regra) | W | `proposal_id, approver, reason, token` | `proposal_id`, `rule_code`, `version`, `status` |
| [`historico_regra`](#historico_regra) | R | `rule_code, from?, to?` | `rule_code`, `domain`, `versions[]` |
| [`impacto_regra`](#impacto_regra) | R | `rule_code, depth=2` | `rule_code`, `depth`, `direct[]`, `transitive[]` |
| [`diff_regras`](#diff_regras) | R | `rule_code, version_a, version_b` | `rule_code`, `version_a`, `version_b`, `changes[]`, `textual[]` |

\* `validar_alteracao` é classificada como R (não altera regras), mas grava manifesto e auditoria na conexão primária.

---

## `consultar_regras`

Busca temporal híbrida de regras vigentes em `as_of` (default: agora).

### Entrada

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `query` | string | sim | Consulta em linguagem natural. Não pode ser vazia. |
| `domain` | string \| null | não | Restringe a um domínio. |
| `as_of` | string \| null | não | Data/hora ISO-8601 (ex.: `2026-06-01` ou `2026-06-01T12:00:00Z`). Default: agora UTC. |
| `limit` | int | não (5) | Quantidade máxima de regras; limitado ao intervalo 1..50. |

### Processamento

1. Valida `query` (vazia → `INVALID_CONTENT`) e `as_of` (data inválida → `INVALID_CONTENT`).
2. Tenta gerar o embedding da consulta; se indisponível, segue em modo lexical (`embedding_unavailable: true`).
3. Aplica o pré-filtro temporal/status/domínio **antes** da busca.
4. Busca lexical + densa com fusão RRF (ver [ARCHITECTURE.md](ARCHITECTURE.md)) e reranker opcional.
5. Em modo normal, persiste manifesto (`decision: "PASS"`, `manifest_persisted: true`). Em `IFABRICA_MCP_READONLY=true`, não persiste (`manifest_persisted: false`, `manifest_id` é um UUID efêmero).

### Saída

```json
{
  "rules": [
    {
      "code": "FIN-REFUND-001",
      "domain": "financeiro",
      "version": 3,
      "natural_language": "Reembolsos acima de R$ 500 exigem aprovação de gerente",
      "content": { "severity": "high", "condition": { "...": "..." }, "action": { "...": "..." } },
      "valid_from": "2026-10-01T00:00:00+00:00",
      "valid_to": null,
      "content_hash": "9f2c...",
      "status": "active",
      "score": 0.032787
    }
  ],
  "manifest_id": "5c1e...",
  "manifest_persisted": true,
  "retrieval_mode": "hybrid",
  "embedding_unavailable": false
}
```

- `score`: pontuação RRF (arredondada para 6 casas). Se o reranker estiver ligado, cada regra também recebe `rerank_score`.
- `retrieval_mode`: `"hybrid"` (embedding disponível) ou `"lexical"` (degradado).
- Ordem: maior score primeiro; empate resolvido por `code`.

### Erros

- `INVALID_CONTENT` — `query` vazia ou `as_of` inválido.
- `DB_UNAVAILABLE` — falha de conexão/consulta no PostgreSQL.

### Segurança

- `proposed`, `rejected` e `draft` nunca aparecem; versões fora da janela de vigência são descartadas no `WHERE`, mesmo com score alto.
- Em modo somente leitura, usa a URL de leitura (`IFABRICA_READONLY_DATABASE_URL`) quando configurada.

---

## `validar_alteracao`

Valida uma alteração descrita contra as regras vigentes e retorna `PASS`, `WARN` ou `BLOCK`. **Falha fechada**: sem banco, retorna `BLOCK` em vez de erro.

### Entrada

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `description` | string | sim | Descrição da alteração (mensagem de commit, intenção, linhas adicionadas). Não pode ser vazia. |
| `affected_files` | string[] \| null | não | Caminhos de arquivo afetados (usados em `condition.files_any`). |
| `domain` | string \| null | não | Restringe a um domínio. |
| `as_of` | string \| null | não | Data/hora ISO-8601 de referência. Default: agora. |

### Processamento

1. Valida `description` (vazia → `INVALID_CONTENT`) e `as_of`.
2. Consulta até `IFABRICA_VALIDATION_CANDIDATE_LIMIT` (default 100) regras candidatas usando pré-filtro temporal + busca híbrida (ou lexical) + reranker opcional.
3. Avalia cada candidata com o motor determinístico (`condition` → `exceptions` → `action`); `high` gera `BLOCK`, `medium`/`low` geram `WARN`; `BLOCK` com confiança < `IFABRICA_MIN_CONFIDENCE` é rebaixado a `WARN`.
4. Decisão: `BLOCK` se houver violações; `WARN` se só houver avisos; `PASS` caso contrário.
5. Persiste manifesto e auditoria na mesma transação.

### Saída (sucesso)

```json
{
  "decision": "BLOCK",
  "violations": [
    {
      "rule_code": "FIN-REFUND-001",
      "version": 3,
      "content_hash": "9f2c...",
      "severity": "high",
      "decision": "BLOCK",
      "reason": "ação proibida detectada: 'sem aprovacao'",
      "confidence": 0.95,
      "natural_language": "Reembolsos acima de R$ 500 exigem aprovação de gerente",
      "valid_from": "2026-10-01T00:00:00+00:00",
      "rule_id": null,
      "score": 0.032787
    }
  ],
  "warnings": [],
  "manifest_id": "8f2c...",
  "retrieval_mode": "hybrid",
  "embedding_unavailable": false,
  "evaluated_rules": 12
}
```

- `violations` e `warnings` compartilham o mesmo formato; a diferença é `decision` (`BLOCK` vs `WARN`).
- Quando uma violação é rebaixada por baixa confiança, ela vai para `warnings` com `decision: "WARN"`, `severity_downgraded: true` e o `reason` acrescido de `(confiança X < mínimo: rebaixado para WARN)`.
- Conteúdo de regra que não segue o schema vira aviso (`decision: "WARN"`, `severity: "medium"`, `confidence: 0.5`).
- `evaluated_rules`: número de regras candidatas efetivamente avaliadas pelo motor (não apenas as citadas).
- `valid_from`: ISO-8601 ou `null` se não disponível.

### Saída (falha fechada)

Se o PostgreSQL estiver indisponível:

```json
{
  "decision": "BLOCK",
  "violations": [],
  "warnings": [],
  "manifest_id": null,
  "errors": [{ "code": "DB_UNAVAILABLE", "message": "não foi possível conectar ao PostgreSQL: ..." }],
  "retrieval_mode": "hybrid",
  "embedding_unavailable": false,
  "evaluated_rules": 0
}
```

- `errors` só aparece nesse caso. O CLI, ao ver `manifest_id: null`, grava um manifesto local de fallback (`.ifabrica/manifests/{uuid}.json`).
- Outros `IfabricaError` (ex.: `INVALID_CONTENT` de entrada) ainda são propagados como erro MCP.

### Erros

- `INVALID_CONTENT` — `description` vazia ou `as_of` inválido.
- `DB_UNAVAILABLE` — **não** é propagado como erro; aparece em `errors[]` com `decision: "BLOCK"`.

### Manifesto e auditoria

- Manifesto: `context = {kind: "validation", description, affected_files, domain, as_of, retrieval_mode, embedding_unavailable, evaluated_rules: [{code, version}]}`; `rules_used` = regras citadas em `violations + warnings` (`{code, version, content_hash}`); `decision`.
- Auditoria: `entity: "manifest"`, `entity_id: manifest_id`, `action: decision.toLowerCase()` (`"pass"`/`"warn"`/`"block"`), `actor: "mcp:validar_alteracao"`, payload com `query_hash`, `decision` e `rules_used`.

---

## `propor_regra`

Cria uma proposta de nova regra ou nova versão. A versão fica com status `proposed` e **não** é ativada nem recuperável até aprovação humana.

### Entrada

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `rule_code` | string | sim | Código da regra (ex.: `FIN-REFUND-001`). |
| `domain` | string | sim | Domínio (ex.: `financeiro`). |
| `content` | object | sim | Conteúdo declarativo (`severity`, `condition`, `action`, `exceptions?`, `rationale?`). |
| `natural_language` | string | sim | Descrição humana da regra. |
| `justification` | string | sim | Justificativa da proposta (humana). |
| `source_ref` | string \| null | não | Referência de origem (PR, ticket, commit). |

### Processamento

1. Bloqueia se `IFABRICA_MCP_READONLY=true` (`BLOCK_NOT_PERMITTED`).
2. Valida `rule_code`, `domain`, `content` (schema fechado), `natural_language` e `justification` (não vazios) → `INVALID_CONTENT`.
3. Calcula `content_hash` canônico e tenta gerar o embedding da `natural_language` (falha é absorvida; `embedding_stored: false`).
4. Em transação: cria a regra se não existir; verifica que o domínio é o mesmo da regra existente; verifica que não há proposta pendente para a regra; calcula a próxima versão (`MAX(version) + 1`); insere a versão `proposed` (`valid_from = agora`, `valid_to = NULL`, `transaction_time = agora`, `author = "mcp:propor_regra"`) e a linha em `rule_approvals`; audita `proposal/proposed`.

### Saída

```json
{
  "proposal_id": "3f1c...",
  "status": "proposed",
  "rule_code": "FIN-REFUND-001",
  "version": 4,
  "content_hash": "b7d1...",
  "embedding_stored": true
}
```

### Erros

- `BLOCK_NOT_PERMITTED` — servidor em modo somente leitura.
- `INVALID_CONTENT` — código/domínio/schema/campos inválidos; domínio divergente do da regra existente; `content` não é objeto.
- `CONFLICT_DETECTED` — já existe proposta pendente para a regra.
- `DB_UNAVAILABLE` — falha no PostgreSQL.

### Observações

- O embedding é armazenado em `rule_versions.embedding` quando disponível; se não, a versão fica com `embedding = NULL`.
- O `proposal_id` é o que deve ser passado a `aprovar_regra`/`rejeitar_regra` (ou `ifabrica approve/reject`).
- A proposta não altera a versão ativa atual.

---

## `aprovar_regra`

Ativa a versão proposta usando um **token humano de uso único** emitido fora do canal do modelo (`ifabrica token issue`).

### Entrada

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `proposal_id` | string (UUID) | sim | ID da proposta retornado por `propor_regra`. |
| `approver` | string | sim | Nome do aprovador; deve coincidir com o `approver` do token. |
| `token` | string | sim | Token em claro emitido por `ifabrica token issue`. |

### Processamento

Em uma transação, com bloqueios (`FOR UPDATE`) na proposta, na regra e no token:

1. Bloqueia se `IFABRICA_MCP_READONLY=true` (`BLOCK_NOT_PERMITTED`).
2. Localiza e bloqueia a proposta (`PROPOSAL_NOT_FOUND` se não existir/ID inválido).
3. Valida o token: presente, hash existente, `used_at IS NULL`, `expires_at > agora`, `approver` coincide → senão `APPROVAL_TOKEN_INVALID`.
4. Verifica se a proposta já foi resolvida; se sim → `CONFLICT_DETECTED` **sem consumir o token**.
5. Marca o token como usado (`used_at`, `used_for = proposal_id`).
6. Atualiza a versão `active` atual da regra para `superseded` com `valid_to = agora` (se existir).
7. Atualiza a versão proposta para `active`, `valid_from = agora`, `valid_to = NULL`, `transaction_time = agora`. Se a versão não estiver mais em `proposed` → `CONFLICT_DETECTED` (rollback de tudo, inclusive consumo do token).
8. Atualiza `rule_approvals` (`approver`, `approved_at`).
9. Audita `proposal/approved` e `rule_version/activated` com ator `approver`.

### Saída

```json
{
  "proposal_id": "3f1c...",
  "rule_code": "FIN-REFUND-001",
  "version": 4,
  "status": "active",
  "content_hash": "b7d1..."
}
```

### Erros

- `BLOCK_NOT_PERMITTED` — servidor em modo somente leitura.
- `INVALID_CONTENT` — `approver` vazio.
- `PROPOSAL_NOT_FOUND` — proposta inexistente ou `proposal_id` não-UUID.
- `APPROVAL_TOKEN_INVALID` — token ausente, inválido, já usado, expirado ou emitido para outro `approver`.
- `CONFLICT_DETECTED` — proposta já aprovada/rejeitada (token não é consumido) ou versão fora do estado `proposed`.
- `DB_UNAVAILABLE` — falha no PostgreSQL.

### Observações

- A versão anterior permanece no histórico e continua recuperável por `as_of` dentro da sua janela `[valid_from, valid_to)`; a nova tem `valid_from = agora`.
- O nome `approver` fica registrado em `rule_approvals` e na auditoria.
- O token é consumido mesmo se a operação posterior falhar? Não: tudo ocorre na mesma transação; erro faz rollback do consumo.

---

## `rejeitar_regra`

Rejeita uma proposta com token humano de uso único. A versão passa a `rejected` e nunca é recuperada.

### Entrada

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `proposal_id` | string (UUID) | sim | ID da proposta. |
| `approver` | string | sim | Nome do aprovador (coincide com o token). |
| `reason` | string | sim | Motivo da rejeição. |
| `token` | string | sim | Token em claro emitido por `ifabrica token issue`. |

### Processamento

1. Bloqueia se `IFABRICA_MCP_READONLY=true` (`BLOCK_NOT_PERMITTED`).
2. Valida `approver` e `reason` não vazios (`INVALID_CONTENT`).
3. Em transação: localiza/bloqueia proposta (`PROPOSAL_NOT_FOUND`), valida o token (`APPROVAL_TOKEN_INVALID`), verifica que a proposta está pendente (`CONFLICT_DETECTED`, sem consumir token), consome o token, marca a versão como `rejected`, preenche `rule_approvals` (`approver`, `rejected_at`, `rejection_reason`) e audita `proposal/rejected` e `rule_version/rejected`.

### Saída

```json
{
  "proposal_id": "3f1c...",
  "rule_code": "FIN-REFUND-001",
  "version": 4,
  "status": "rejected"
}
```

### Erros

- `BLOCK_NOT_PERMITTED`, `INVALID_CONTENT`, `PROPOSAL_NOT_FOUND`, `APPROVAL_TOKEN_INVALID`, `CONFLICT_DETECTED`, `DB_UNAVAILABLE` — mesmas condições de `aprovar_regra`.

---

## `historico_regra`

Lista todas as versões de uma regra, com vigência, status, autor, hash e conteúdo.

### Entrada

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `rule_code` | string | sim | Código da regra. |
| `from` | string \| null | não | Início do intervalo ISO-8601. O nome JSON é `from` (o parâmetro interno é `from_`, com alias `from`). |
| `to` | string \| null | não | Fim do intervalo ISO-8601. |

### Filtro de intervalo

Se `from`/`to` forem informados, retorna versões cuja janela `[valid_from, valid_to)` **se sobrepõe** ao intervalo `[from, to)`:

- Com `from`: `valid_to IS NULL OR valid_to > from`.
- Com `to`: `valid_from < to`.
- Sem filtros: todas as versões (inclusive `proposed` e `rejected`), ordenadas por `version` crescente.

### Saída

```json
{
  "rule_code": "FIN-REFUND-001",
  "domain": "financeiro",
  "versions": [
    {
      "id": "e1...",
      "rule_id": "a2...",
      "code": "FIN-REFUND-001",
      "domain": "financeiro",
      "version": 1,
      "content": { "...": "..." },
      "natural_language": "Reembolsos acima de R$ 100 exigem aprovação do líder de atendimento",
      "valid_from": "2025-01-01T00:00:00+00:00",
      "valid_to": "2026-03-01T00:00:00+00:00",
      "transaction_time": "2026-12-19T20:00:00+00:00",
      "author": "seed",
      "status": "superseded",
      "source_ref": "seed",
      "content_hash": "..."
    }
  ]
}
```

### Erros

- `RULE_NOT_FOUND` — regra inexistente.
- `INVALID_CONTENT` — `from`/`to` em formato inválido.
- `DB_UNAVAILABLE` — falha no PostgreSQL.

---

## `impacto_regra`

Retorna dependências diretas e transitivas da regra no grafo Neo4j.

### Entrada

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `rule_code` | string | sim | Código da regra. |
| `depth` | int | não (2) | Profundidade máxima em hops; limitada a 1..5 (valores fora do intervalo são ajustados). |

### Processamento

1. Confirma no PostgreSQL que a regra existe (`RULE_NOT_FOUND`) e abre a conexão de leitura.
2. Consulta o Neo4j em busca das relações diretas `DEPENDS_ON|OVERRIDES|CONFLICTS_WITH` em qualquer direção e dos caminhos de 1..`depth` hops.
3. Retorna `depth` já ajustado ao intervalo.

### Saída

```json
{
  "rule_code": "FIN-REFUND-001",
  "depth": 2,
  "direct": [
    {
      "code": "FIN-REFUND-002",
      "relationship": "DEPENDS_ON",
      "outgoing": true,
      "since_version": 2,
      "condition": null,
      "reason": null
    }
  ],
  "transitive": [
    { "code": "FIN-REFUND-002", "depth": 1, "relationships": ["DEPENDS_ON"] }
  ]
}
```

- `outgoing`: `true` se a relação sai da regra consultada (`startNode(rel) = r`), `false` se chega a ela.
- `transitive[].relationships`: tipos de relacionamento ao longo do caminho.

### Erros

- `RULE_NOT_FOUND` — regra inexistente no PostgreSQL.
- `GRAPH_UNAVAILABLE` — Neo4j inacessível ou erro na consulta.
- `DB_UNAVAILABLE` — falha no PostgreSQL.

### Observações

- Na Fase 1 o grafo não é sincronizado automaticamente; se estiver vazio, `direct` e `transitive` retornam `[]`. A sincronização está prevista para a Fase 2.
- A ferramenta é classificada como R e usa a conexão de leitura.

---

## `diff_regras`

Compara duas versões de uma regra e retorna um diff estruturado (e sua forma textual).

### Entrada

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `rule_code` | string | sim | Código da regra. |
| `version_a` | int | sim | Versão de origem. |
| `version_b` | int | sim | Versão de destino. |

### Processamento

1. Busca as duas versões no PostgreSQL.
2. Compara recursivamente `{natural_language, content}`: para cada campo folha alterado, adiciona `{field, from, to}`; o caminho usa notação pontuada (ex.: `content.condition.amount_gte`, `natural_language`).
3. Gera `textual` com uma linha por mudança (`campo: valor_antigo → valor_novo`).

### Saída

```json
{
  "rule_code": "FIN-REFUND-001",
  "version_a": 2,
  "version_b": 3,
  "changes": [
    { "field": "natural_language", "from": "Reembolsos acima de R$ 300...", "to": "Reembolsos acima de R$ 500..." },
    { "field": "content.condition.amount_gte", "from": 300.0, "to": 500.0 }
  ],
  "textual": [
    "natural_language: 'Reembolsos acima de R$ 300...' → 'Reembolsos acima de R$ 500...'",
    "content.condition.amount_gte: 300.0 → 500.0"
  ]
}
```

- Versões iguais retornam `changes: []` e `textual: []`.
- Campos ausentes em um dos lados aparecem como `null`.

### Erros

- `VERSION_NOT_FOUND` — `version_a` ou `version_b` não existe para a regra.
- `DB_UNAVAILABLE` — falha no PostgreSQL.

---

## Como o CLI usa o contrato

O CLI `ifabrica` é um cliente MCP stdio:

- Por padrão inicia `sys.executable -m ifabrica.mcp_server`; `IFABRICA_MCP_COMMAND` (ex.: `uvx ifabrica-business-rules-mcp`) sobrescreve o comando.
- Cada comando abre uma sessão MCP, faz `initialize`, chama a ferramenta correspondente e encerra. O timeout é `IFABRICA_MCP_CLIENT_TIMEOUT` (default 90 s).
- Mapeamento de comandos:

| Comando CLI | Ferramenta MCP |
|---|---|
| `ifabrica consultar_regras --query ...` | `consultar_regras` |
| `ifabrica validate ...` | `validar_alteracao` (com fallback local) |
| `ifabrica propose ...` | `propor_regra` |
| `ifabrica approve ...` | `aprovar_regra` |
| `ifabrica reject ...` | `rejeitar_regra` |
| `ifabrica historico ...` | `historico_regra` |
| `ifabrica impacto ...` | `impacto_regra` |
| `ifabrica diff ...` | `diff_regras` |

- `ifabrica token issue`, `ifabrica db migrate`, `ifabrica db seed` e `ifabrica install-hooks` **não** passam pelo MCP: o primeiro é o canal humano de tokens; os demais são operação local.
- Em erro `ToolError("CODIGO: mensagem")`, o CLI imprime `✗ ifabrica: CODIGO: mensagem` e sai com código 1 (ou 0/1 conforme a decisão no caso do `validate`).
- `ifabrica approve`/`reject` aceitam `--token` ou a variável `IFABRICA_APPROVAL_TOKEN` (nunca envie o token ao modelo).
