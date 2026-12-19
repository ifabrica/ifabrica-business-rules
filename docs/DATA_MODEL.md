# Modelo de dados

> Fonte de verdade: **PostgreSQL 16 + pgvector** (`src/ifabrica/storage/migrations/001_init.sql`). O **Neo4j Community 5** guarda o grafo de dependências, cuja sincronização está prevista para a Fase 2.

## PostgreSQL

### Visão das tabelas

| Tabela | Papel | Imutabilidade |
|---|---|---|
| `schema_migrations` | Controle de migrações aplicadas | Insert-only |
| `business_rules` | Identidade estável da regra (`code`, `domain`) | `code` único; `domain` imutável na prática |
| `rule_versions` | Versões da regra, append-only | Conteúdo/hash nunca são alterados; transições atualizam `status`, `valid_from`, `valid_to`, `transaction_time` |
| `rule_approvals` | Fila de aprovação das propostas | Linha criada na proposta; atualizada ao aprovar/rejeitar |
| `approval_tokens` | Tokens humanos de uso único (apenas hash) | `used_at`/`used_for` preenchidos uma vez |
| `validation_manifests` | Manifesto de decisão ("o que o agente sabia") | Insert-only |
| `rule_audit_log` | Trilha de auditoria | Insert-only |

### `business_rules`

```sql
CREATE TABLE business_rules (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  code        TEXT UNIQUE NOT NULL,   -- ex.: FIN-REFUND-001
  domain      TEXT NOT NULL,          -- ex.: financeiro, frete, rh
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

- `code`: identificador estável no formato `PREFIXO...-NNN` (ex.: `FIN-REFUND-001`), validado por `domain/identifiers.py`: `^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-[0-9]{3}$`.
- `domain`: minúsculas/números/`_`/`-`, 2–40 caracteres (`^[a-z][a-z0-9_-]{1,39}$`).
- O domínio de uma regra existente não pode ser alterado: propor uma versão com domínio divergente retorna `INVALID_CONTENT`.

### `rule_versions`

```sql
CREATE TABLE rule_versions (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  rule_id           UUID NOT NULL REFERENCES business_rules(id),
  version           INT  NOT NULL,
  content           JSONB NOT NULL,
  natural_language  TEXT  NOT NULL,
  embedding         VECTOR(768),
  search_vector     tsvector GENERATED ALWAYS AS (
    to_tsvector('portuguese'::regconfig,
      coalesce(natural_language, '') || ' ' || coalesce(content::text, ''))
  ) STORED,
  valid_from        TIMESTAMPTZ NOT NULL,
  valid_to          TIMESTAMPTZ,            -- NULL = vigente
  transaction_time  TIMESTAMPTZ NOT NULL DEFAULT now(),
  author            TEXT NOT NULL,
  status            TEXT NOT NULL CHECK (status IN
                      ('draft','proposed','approved','active','superseded','rejected')),
  source_ref        TEXT,                   -- commit, ticket, PR
  content_hash      TEXT NOT NULL,          -- SHA-256 do conteúdo canônico
  UNIQUE (rule_id, version)
);
```

Campos e convenções:

- **`version`**: inteiro sequencial por regra, começando em 1 e nunca reutilizado (a próxima é `MAX(version) + 1`).
- **`content`**: JSON declarativo validado por `domain/models.py` (veja abaixo).
- **`natural_language`**: descrição humana da regra; usada na busca e exibida nas citações.
- **`embedding`**: vetor de 768 dimensões gerado a partir de `natural_language`. Pode ser `NULL` quando o provider está desabilitado/indisponível — a busca degrada para lexical.
- **`search_vector`**: coluna gerada (`tsvector`, config `portuguese`) para BM25; indexada por GIN. Inclui `natural_language` e a serialização textual de `content`.
- **Janela de vigência**: `[valid_from, valid_to)`. `valid_to = NULL` significa "sem fim previsto". Em `as_of`, a versão está vigente se `valid_from <= as_of < valid_to` (ou `valid_to IS NULL`).
- **`transaction_time`**: tempo de transação (registro de quando a linha foi inserida/ativada). O modelo é bi-temporal: vigência de negócio (`valid_from`/`valid_to`) + tempo de sistema (`transaction_time`, `created_at`, auditoria).
- **`status`**: ciclo de vida descrito adiante.
- **`source_ref`**: referência de origem (PR, ticket, commit).
- **`content_hash`**: SHA-256 (hex) do JSON canônico de `{rule_code, domain, content, natural_language}`, com chaves ordenadas, `ensure_ascii=False`, separadores `(",", ":")`. É a proveniência citada em todo resultado.
- **`UNIQUE (rule_id, version)`**: impede versões duplicadas por regra.

Índices:

| Índice | Definição | Uso |
|---|---|---|
| `idx_rule_versions_temporal` | `(rule_id, valid_from, valid_to)` | Filtro temporal por regra |
| `idx_rule_versions_embedding` | `ivfflat (embedding vector_cosine_ops) WITH (lists = 100)` | Busca densa por cosseno |
| `idx_rule_versions_search` | `gin (search_vector)` | Busca lexical |
| `idx_rule_versions_lookup` | `(status, valid_from, valid_to)` | Pré-filtro de vigência |
| `uq_rule_versions_one_active` | único parcial `(rule_id) WHERE status = 'active'` | Garante no máximo uma versão ativa por regra |

> O índice `ivfflat` é criado com a tabela vazia; para cargas grandes, pode ser recriado após o seed para melhorar o recall (não é necessário no projeto-exemplo).

### Conteúdo declarativo (`content`)

O schema é fechado (`extra="forbid"`):

```json
{
  "severity": "high",
  "rationale": "Limite atual; reembolsos acima de R$ 500 não podem ser automáticos.",
  "condition": {
    "description_any": ["reembolso", "estorno"],
    "description_all": [],
    "files_any": ["src/refunds.py"],
    "amount_gte": 500,
    "amount_lt": null,
    "percent_gte": null,
    "percent_lt": null
  },
  "action": {
    "message": "Reembolsos acima de R$ 500 exigem aprovação de gerente",
    "forbids_any": ["sem aprovacao", "automatico"],
    "requires_any": ["aprovacao de gerente"]
  },
  "exceptions": [
    {
      "description_any": ["reembolso duplicado"],
      "amount_lt": null
    }
  ]
}
```

- **`severity`** (obrigatório): `high` | `medium` | `low`.
- **`condition`** (obrigatório): ao menos um critério. Todos os grupos informados são combinados com AND; listas usam OR. `description_any`/`description_all`/`files_any` comparam termos normalizados (sem acento, minúsculos) por substring; `files_any` usa globs (`*`, `?`, `**`). `amount_gte`/`amount_lt` e `percent_gte`/`percent_lt` comparam com os valores extraídos da descrição (maior valor monetário em reais e maior percentual). `gte` não pode ser negativo e, se ambos existirem, `gte < lt`.
- **`action`** (obrigatório): ao menos `forbids_any` ou `requires_any`; `message` é opcional.
- **`exceptions`** (opcional, default `[]`): lista de condições; se qualquer uma casar, a regra não é aplicada.
- **`rationale`** (opcional): justificativa textual; não pode ser string vazia.

### Estados e transições

```
            propor_regra                aprovar_regra
 (novo) ──────────────────────► proposed ───────────────► active
                                    │                       │
                                    │ rejeitar_regra        │ aprovar_regra (nova versão)
                                    ▼                       ▼
                                 rejected             superseded
```

| Status | Significado | Recuperável em consultas? |
|---|---|---|
| `draft` | Reservado (não usado na v1) | Não |
| `proposed` | Proposta aguardando token humano | Não |
| `approved` | Reservado (não usado na v1) | Não |
| `active` | Versão vigente (no máximo uma por regra) | Sim, se `valid_from <= as_of` |
| `superseded` | Versão que esteve ativa e foi substituída; `valid_to` preenchido | Sim, somente se `as_of` cai em `[valid_from, valid_to)` |
| `rejected` | Proposta rejeitada | Não |

Transições implementadas:

- `proposed → active`: `aprovar_regra` marca a anterior `active` como `superseded` com `valid_to = agora`, define `valid_to = NULL`, `valid_from = agora` e `transaction_time = agora` na versão nova. A versão nova é a `proposed` da proposta.
- `proposed → rejected`: `rejeitar_regra` define `status = rejected` e atualiza `transaction_time`.
- Não existe transição a partir de `superseded`/`rejected`, nem exclusão de versões.

Seed: cada documento de regra traz `versions`; exatamente **uma** versão deve ter `valid_to` nulo (recebe `active`) e as demais recebem `superseded`. As janelas não podem se sobrepor (ordenadas por versão, `prev.valid_to <= cur.valid_from`), e `valid_to > valid_from` quando informado.

### `rule_approvals`

```sql
CREATE TABLE rule_approvals (
  proposal_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  rule_id          UUID NOT NULL REFERENCES business_rules(id),
  proposed_version INT NOT NULL,
  justification    TEXT NOT NULL,
  approver         TEXT,                  -- NULL até aprovação/rejeição
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  approved_at      TIMESTAMPTZ,
  rejected_at      TIMESTAMPTZ,
  rejection_reason TEXT,
  UNIQUE (rule_id, proposed_version)
);
```

- Criada junto com a versão `proposed`; `justification` é obrigatória.
- O código aceita no máximo uma proposta pendente por regra (`approved_at IS NULL AND rejected_at IS NULL`), verificado dentro da transação com bloqueio da linha da regra.
- `approver`, `approved_at` ou `rejected_at`/`rejection_reason` são preenchidos na resolução.
- Índice parcial `idx_rule_approvals_pending` em `(rule_id, proposed_version)` para propostas abertas.
- `proposal_id` é o identificador usado por `aprovar_regra`, `rejeitar_regra`, `ifabrica approve` e `ifabrica reject`.

### `approval_tokens`

```sql
CREATE TABLE approval_tokens (
  id          UUID NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  token_hash  TEXT PRIMARY KEY,          -- SHA-256 do token em claro
  approver    TEXT NOT NULL,
  issued_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at  TIMESTAMPTZ NOT NULL,
  used_at     TIMESTAMPTZ,
  used_for    UUID
);
```

- **Somente o hash SHA-256 é armazenado**; o token em claro (`secrets.token_urlsafe(32)`) é exibido uma vez por `ifabrica token issue`.
- `approver` vincula o token ao humano que o emitiu; a aprovação/rejeição exige o mesmo nome.
- `expires_at = issued_at + IFABRICA_APPROVAL_TOKEN_TTL_MINUTES` (default 15).
- `used_at`/`used_for` marcam o consumo único (proposta resolvida). Token usado ou expirado retorna `APPROVAL_TOKEN_INVALID`.
- Índice `idx_approval_tokens_expires` em `expires_at` (apoio à limpeza/expiração).

### `validation_manifests`

```sql
CREATE TABLE validation_manifests (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  query_hash  TEXT NOT NULL,
  context     JSONB NOT NULL,
  rules_used  JSONB NOT NULL,             -- [{code, version, content_hash}]
  decision    TEXT NOT NULL CHECK (decision IN ('PASS','WARN','BLOCK')),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

- `query_hash`: SHA-256 do JSON canônico de `context`.
- `context` de validação (`validar_alteracao`): `kind: "validation"`, `description`, `affected_files`, `domain`, `as_of`, `retrieval_mode` (`"hybrid"` ou `"lexical"`), `embedding_unavailable`, `evaluated_rules: [{code, version}]`.
- `context` de consulta (`consultar_regras`): `kind: "query"`, `query`, `domain`, `as_of`, `limit`, `retrieval_mode`, `embedding_unavailable`.
- `rules_used`: regras efetivamente citadas na decisão (violações + avisos na validação; regras retornadas na consulta), deduplicadas por `(code, version)`, cada uma com `content_hash`.
- `decision`: `PASS`, `WARN` ou `BLOCK`. Consultas bem-sucedidas gravam `PASS`.
- Manifestos são insert-only. Quando não é possível persistir (ex.: banco indisponível), o CLI grava um JSON local em `.ifabrica/manifests/{uuid}.json` (veja [GATE.md](GATE.md)).

### `rule_audit_log`

```sql
CREATE TABLE rule_audit_log (
  id          BIGSERIAL PRIMARY KEY,
  entity      TEXT NOT NULL,
  entity_id   UUID NOT NULL,
  action      TEXT NOT NULL,
  actor       TEXT NOT NULL,
  payload     JSONB,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

Ações registradas pela implementação:

| `entity` | `action` | `actor` | Quando |
|---|---|---|---|
| `rule_version` | `seeded` | `seed` | Carga de seed |
| `proposal` | `proposed` | `mcp:propor_regra` | Criação da proposta |
| `proposal` | `approved` / `rejected` | `approver` | Resolução com token |
| `rule_version` | `activated` / `rejected` | `approver` | Transição de status da versão |
| `manifest` | `pass` / `warn` / `block` | `mcp:validar_alteracao` | Toda validação |
| `token` | `issued` | `approver` | Emissão de token pelo CLI |
| `gate` | `GATE_BYPASS_ATTEMPT` | nome git do ator | Bypass explícito do gate |

Índices: `idx_audit_entity (entity, entity_id)`; `idx_validation_manifests_created (created_at)` e `idx_validation_manifests_decision (decision)`.

### Migrações

- Arquivos SQL ficam em `src/ifabrica/storage/migrations/` e são empacotados como recursos do módulo.
- `ifabrica db migrate` cria `schema_migrations(version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ)` se não existir e aplica, em ordem de nome, cada arquivo ainda não registrado — cada arquivo em sua própria transação, com o registro em `schema_migrations` na mesma transação.
- `001_init.sql` cria a extensão `vector`, as tabelas e os índices descritos acima.
- O `docker-compose.yml` também monta `001_init.sql` em `/docker-entrypoint-initdb.d`, mas isso só roda na inicialização de um volume vazio; `db migrate` continua sendo o caminho idempotente para volumes existentes.

## Seed (YAML/JSON)

Um arquivo por regra em `examples/ecommerce-demo/rules/` (ou qualquer diretório passado a `ifabrica db seed`):

```yaml
rule_code: FIN-REFUND-001
domain: financeiro
versions:
  - version: 1
    valid_from: "2025-01-01T00:00:00Z"
    valid_to: "2026-03-01T00:00:00Z"
    natural_language: "Reembolsos acima de R$ 100 exigem aprovação do líder de atendimento"
    source_ref: seed
    author: seed            # opcional, default "seed"
    content:
      severity: high
      condition: { description_any: [reembolso], amount_gte: 100 }
      action:
        message: "..."
        forbids_any: [sem aprovacao, automatico]
      exceptions: []
  - version: 3
    valid_from: "2026-10-01T00:00:00Z"
    valid_to: null
    natural_language: "Reembolsos acima de R$ 500 exigem aprovação de gerente"
    content: { ... }
```

Validações do carregador:

- O diretório aceita `.yaml`, `.yml` e `.json`; um arquivo pode conter um documento, uma lista de documentos ou `{rules: [...]}`.
- `rule_code` único no diretório e válido; `domain` válido.
- `versions` não vazia, versões únicas, `version >= 1`.
- Exatamente uma versão com `valid_to: null` (recebe `status = 'active'`); as demais recebem `superseded`.
- Janelas de vigência sem sobreposição: ordenadas por versão, `prev.valid_to` deve existir e ser `<= cur.valid_from`; `valid_to > valid_from` quando não nulo.
- `natural_language` não vazio; `content` validado pelo schema declarativo; `content_hash` recalculado.
- A carga é idempotente por `(rule_code, version)` (`ON CONFLICT DO NOTHING`). `--reset` trunca auditoria, manifestos, aprovações, tokens, versões e regras antes de inserir.
- Embeddings são gerados para `natural_language` quando o provider está disponível (`--no-embed` desativa).

## Neo4j (grafo de dependências)

Modelo planejado (ADR-0002), parcialmente consumido na Fase 1:

**Nós**

```
(:Rule {code, domain})
(:Concept {name})     -- ex.: Pedido, Cliente, NotaFiscal
(:Domain {name})
```

**Relacionamentos**

```
(:Rule)-[:DEPENDS_ON     {since_version}]->(:Rule)
(:Rule)-[:OVERRIDES      {condition}]->(:Rule)
(:Rule)-[:CONFLICTS_WITH {reason}]->(:Rule)
(:Rule)-[:APPLIES_TO]->(:Concept)
(:Rule)-[:BELONGS_TO]->(:Domain)
```

Consultas de `impacto_regra` (já implementadas em `storage/neo4j.py`):

- **Diretas** (`direct`): vizinhos de `(:Rule {code})` conectados por `DEPENDS_ON`, `OVERRIDES` ou `CONFLICTS_WITH`, em qualquer direção, retornando `code`, `relationship`, `outgoing`, `since_version`, `condition`, `reason`. O relacionamento é retornado na direção original do grafo (`startNode(rel) = r`).
- **Transitivas** (`transitive`): caminhos de 1 a `depth` hops (limitado a 1..5) a partir da regra, retornando `code`, `depth` e a lista de tipos de relacionamento no caminho. `depth` é convertido para inteiro e validado antes de ser interpolado na consulta; o `code` é parametrizado.
- A ferramenta primeiro confirma a existência da regra no PostgreSQL (`RULE_NOT_FOUND`) e usa o Neo4j apenas para o grafo.
- Falha de conexão/consulta no Neo4j vira `GRAPH_UNAVAILABLE`.

**Sincronização (Fase 2)** — prevista para ser disparada pela aprovação (`aprovar_regra`): propagar versões ativas para o Neo4j via `MERGE`, mantendo versões `superseded` com `valid_to` para consultas históricas. Na Fase 1 o grafo não é populado automaticamente; `impacto_regra` retorna as listas vazias se o grafo estiver vazio, e `GRAPH_UNAVAILABLE` se o Neo4j não estiver acessível.

## Invariantes

1. Uma regra tem no máximo uma versão `active` (índice único parcial) e no máximo uma proposta pendente.
2. O conteúdo e o `content_hash` de uma versão nunca mudam após a inserção; apenas `status`, `valid_from`, `valid_to` e `transaction_time` podem transitar nas aprovações/rejeições.
3. Toda versão `active` tem `valid_to IS NULL`; toda `superseded` tem `valid_to` preenchido e `valid_to > valid_from`.
4. Versões `proposed` e `rejected` nunca aparecem em `consultar_regras` nem em `validar_alteracao`.
5. Toda decisão de validação/consulta normal gera manifesto; toda escrita e todo bypass geram auditoria.
6. Tokens nunca são armazenados em claro e só podem ser consumidos uma vez, pelo `approver` correto, antes da expiração.
