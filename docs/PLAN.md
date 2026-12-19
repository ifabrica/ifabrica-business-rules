# 📘 Plano de Implementação — `ifabrica-business-rules`

> **Licença**: MIT · **Versão do documento**: 1.0 (dezembro/2026) · **Status**: aprovado para início da Fase 0

---

## 1. Sumário executivo

`ifabrica-business-rules` é uma ferramenta open-source (MIT) de **governança de regras de negócio assistida por IA**, operando como um **servidor MCP** que expõe um acervo de regras versionadas, temporalmente filtradas e criptograficamente rastreadas. Antes de qualquer agente de IA aplicar uma alteração em um sistema-alvo, um **gate executável** (hook git) consulta a base e bloqueia, avisa ou libera a alteração — sempre citando a versão exata da regra consultada. Toda decisão de validação gera um `manifest` que registra "o que o agente sabia quando decidiu".

O projeto se posiciona na interseção de três disciplinas consolidadas em 2026: **Temporal RAG**, **Guardrails Executáveis** e **Context Versioning**.

---

## 2. Escopo e não-escopo

### 2.1 Em escopo (v1)

- Ingestão estruturada de regras via JSON/YAML e via linguagem natural com extração assistida.
- Armazenamento bi-temporal (tempo de negócio + tempo de transação) em PostgreSQL com pgvector.
- Grafo de dependências em Neo4j desde o início.
- Servidor MCP com ferramentas de leitura, proposta e aprovação de regras.
- Gate executável via **git hook** (`pre-commit` e `pre-push`).
- Recuperação temporal: filtragem por vigência **antes** do ranking semântico.
- Histórico completo por versão com proveniência (SHA-256 + manifest de decisão).
- Suporte de primeira classe a **Claude Code**, **Cursor** e **Grok Build**.
- Distribuição via Docker Compose e `uvx`.

### 2.2 Fora de escopo (v1)

- UI web para gestão de regras (CLI apenas).
- Multi-tenancy com isolamento forte (schema preparado, mas single-tenant).
- Execução de regras em runtime do sistema-alvo (validação é sobre *alterações*, não sobre dados em produção).
- Fine-tuning de modelos.
- Integração nativa com VS Code e Codex (Fase 2).
- Assinatura criptográfica com Sigstore/cosign (SHA-256 na v1).

### 2.3 Princípios de design

1. **Falha fechada** — sem conectividade com a base, o gate bloqueia por padrão (configurável).
2. **Determinismo sobre similaridade** — filtros temporais e de domínio atuam antes do ranking vetorial.
3. **Proveniência obrigatória** — toda decisão cita `rule_code`, `version`, `content_hash`.
4. **Aprovação humana fora do canal do modelo** — o agente nunca autoaprova.
5. **Simplicidade operacional** — Postgres + Neo4j, nada mais, na v1.

---

## 3. Decisões arquiteturais (ADR condensado)

| # | Decisão | Escolha | Justificativa |
|---|---|---|---|
| ADR-01 | Linguagem do servidor MCP | **Python 3.11+ com FastMCP** | Ecossistema RAG/ML maduro; `uvx` para distribuição; alinhado a `knowledge-rag` e `FastEmbed`. |
| ADR-02 | Grafo | **Neo4j desde a v1** | Requisito do projeto; consultas de impacto nativas. |
| ADR-03 | Embeddings | **Híbrido** — FastEmbed (ONNX) local por padrão, API opcional | Auto-suficiência, offline, MIT-friendly; qualidade superior via API sob demanda. |
| ADR-04 | Clientes prioritários | **Claude Code + Cursor + Grok Build** na Fase 1 | MCP + hooks maduros nesses clientes. |
| ADR-05 | Mecanismo de gate | **git hook** (pre-commit + pre-push) | Universal, funciona com qualquer editor/agente. |
| ADR-06 | Formato de regra | **JSON/YAML estruturado + texto NL** | Simples, versionável, difável. DSL só se doer. |
| ADR-07 | Aprovação | **CLI** (`ifabrica approve`) | Simples; UI quando o time justificar. |
| ADR-08 | Tenancy | **Single-tenant** com schema preparado | Reduz complexidade na v1. |
| ADR-09 | Distribuição | **Docker Compose + `uvx`** | Cobre self-hosting e uso rápido. |
| ADR-10 | Projeto-exemplo | **E-commerce fictício público** | Valida o MVP sem depender de código proprietário. |
| ADR-11 | Proveniência | **SHA-256** por versão | Simples, verificável, sem PKI. |
| ADR-12 | Busca | **Híbrida** (BM25 + dense) com pré-filtro temporal | Padrão de mercado em Temporal RAG. |

---

## 4. Arquitetura

### 4.1 Diagrama lógico

```
┌──────────────────────────────────────────────────────────────────┐
│  Clientes MCP                                                     │
│  Claude Code  ·  Cursor  ·  Grok Build  ·  (v2: VS Code, Codex)   │
└──────────────┬───────────────────────────────────────────────────┘
               │ MCP (stdio)
┌──────────────▼───────────────────────────────────────────────────┐
│  ifabrica-business-rules-mcp                                      │
│                                                                   │
│  Tools: consultar_regras · validar_alteracao · propor_regra ·     │
│         aprovar_regra · rejeitar_regra · historico_regra ·        │
│         impacto_regra · diff_regras                               │
└───┬─────────────────────┬───────────────────────┬────────────────┘
    │                     │                       │
┌───▼────────────┐  ┌─────▼──────┐         ┌──────▼─────┐
│  PostgreSQL    │  │  Neo4j     │         │  FastEmbed │
│  + pgvector    │  │  Community │         │  (local)   │
│  (truth store) │  │  (graph)   │         │  + API opt.│
└───────┬────────┘  └─────┬──────┘         └────────────┘
        │                 │
        └────────┬────────┘
                 │
        ┌────────▼─────────┐
        │  git hook        │
        │  (pre-commit /   │
        │   pre-push)      │
        │  → ifabrica CLI  │
        └──────────────────┘
```

### 4.2 Fluxo de decisão (gate)

```
[agente propõe alteração]
       │
       ▼
[git commit attempt]
       │
       ▼
pre-commit hook → `ifabrica validate --staged`
       │
       ▼
MCP `validar_alteracao` (stdin/stdout)
       │
       ├─► filtro temporal: valid_from <= now < valid_to
       ├─► filtro de domínio + status = 'active'
       ├─► busca híbrida (BM25 + dense) → top-k
       └─► verificação de conflitos declarados
       │
       ▼
decisão:
   PASS  → commit autorizado
   WARN  → commit autorizado, log + manifest gerado
   BLOCK → commit rejeitado, regra citada, exit 1
       │
       ▼
manifest persistido: {id, query_hash, rules:[{code, version, content_hash}], decision}
```

### 4.3 Estratégia de recuperação (Temporal RAG)

1. **Pré-filtro rígido** (`WHERE valid_from <= :as_of AND (valid_to IS NULL OR :as_of < valid_to) AND status = 'active' AND domain IN :domains`).
2. **Busca híbrida**: BM25 (via `tsvector`) combinada com similaridade vetorial (`pgvector`), fusão por Reciprocal Rank Fusion.
3. **Reranking opcional** com cross-encoder local (`bge-reranker-base` via `FastEmbed`).
4. **Fallback**: se embeddings indisponíveis, degrada para BM25 e registra `embedding_unavailable: true` no manifest.
5. **Nunca** retorna regra fora da vigência, mesmo que o score seja alto.

---

## 5. Modelo de dados

### 5.1 PostgreSQL (fonte de verdade)

```sql
-- Identidade estável da regra
CREATE TABLE business_rules (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  code          TEXT UNIQUE NOT NULL,        -- ex.: FIN-REFUND-001
  domain        TEXT NOT NULL,                -- ex.: financeiro, frete, rh
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Versões imutáveis (append-only)
CREATE TABLE rule_versions (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  rule_id           UUID NOT NULL REFERENCES business_rules(id),
  version           INT  NOT NULL,
  content           JSONB NOT NULL,           -- regra estruturada
  natural_language  TEXT  NOT NULL,
  embedding         VECTOR(768),
  valid_from        TIMESTAMPTZ NOT NULL,
  valid_to          TIMESTAMPTZ,               -- NULL = vigente
  transaction_time  TIMESTAMPTZ NOT NULL DEFAULT now(),
  author            TEXT NOT NULL,
  status            TEXT NOT NULL CHECK (status IN
                      ('draft','proposed','approved','active','superseded','rejected')),
  source_ref        TEXT,                      -- commit, ticket, PR
  content_hash      TEXT NOT NULL,             -- SHA-256 do conteúdo canônico
  UNIQUE (rule_id, version)
);

-- Fila de aprovação
CREATE TABLE rule_approvals (
  proposal_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  rule_id       UUID NOT NULL REFERENCES business_rules(id),
  proposed_version INT NOT NULL,
  justification TEXT NOT NULL,
  approver      TEXT,                          -- NULL até aprovação
  approved_at   TIMESTAMPTZ,
  rejected_at   TIMESTAMPTZ,
  rejection_reason TEXT
);

-- Manifest de decisão (o que o agente sabia quando decidiu)
CREATE TABLE validation_manifests (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  query_hash    TEXT NOT NULL,
  context       JSONB NOT NULL,                -- descrição + arquivos afetados
  rules_used    JSONB NOT NULL,                -- [{code, version, content_hash}]
  decision      TEXT NOT NULL CHECK (decision IN ('PASS','WARN','BLOCK')),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Auditoria imutável
CREATE TABLE rule_audit_log (
  id          BIGSERIAL PRIMARY KEY,
  entity      TEXT NOT NULL,                   -- 'rule_version' | 'proposal' | 'manifest'
  entity_id   UUID NOT NULL,
  action      TEXT NOT NULL,                   -- 'created' | 'approved' | 'blocked' | ...
  actor       TEXT NOT NULL,
  payload     JSONB,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Índices críticos
CREATE INDEX ON rule_versions (rule_id, valid_from, valid_to);
CREATE INDEX ON rule_versions USING ivfflat (embedding vector_cosine_ops);
CREATE INDEX ON validation_manifests (created_at);
```

### 5.2 Neo4j (grafo de dependências)

**Nós**
```
(:Rule {code, domain})
(:Concept {name})         -- Pedido, Cliente, NotaFiscal
(:Domain {name})
```

**Relacionamentos**
```
(:Rule)-[:DEPENDS_ON      {since_version}]->(:Rule)
(:Rule)-[:OVERRIDES       {condition}]->(:Rule)
(:Rule)-[:CONFLICTS_WITH  {reason}]->(:Rule)
(:Rule)-[:APPLIES_TO]->(:Concept)
(:Rule)-[:BELONGS_TO]->(:Domain)
```

**Sincronização** — um worker (ou gatilho no `aprovar_regra`) propaga versões ativas para o Neo4j via `MERGE`; versões `superseded` permanecem no grafo com propriedade `valid_to` para permitir consultas históricas.

---

## 6. Contrato do servidor MCP

### 6.1 Ferramentas

| Nome | Tipo | Input | Output | Erros |
|---|---|---|---|---|
| `consultar_regras` | R | `{query, domain?, as_of?, limit=5}` | `{rules:[{code,version,natural_language,content,valid_from,valid_to,score,content_hash}], manifest_id}` | `DB_UNAVAILABLE`, `EMBEDDING_UNAVAILABLE` (degrada) |
| `validar_alteracao` | R | `{description, affected_files?, domain?, as_of?}` | `{decision:"PASS"\|"WARN"\|"BLOCK", violations:[{rule_code,version,reason,severity}], warnings:[...], manifest_id}` | `DB_UNAVAILABLE` (falha fechada → BLOCK) |
| `propor_regra` | W | `{rule_code, domain, content, natural_language, justification, source_ref?}` | `{proposal_id, status:"proposed"}` | `RULE_NOT_FOUND`, `INVALID_CONTENT` |
| `aprovar_regra` | W | `{proposal_id, approver, token}` | `{version, status:"active"}` | `APPROVAL_TOKEN_INVALID`, `PROPOSAL_NOT_FOUND` |
| `rejeitar_regra` | W | `{proposal_id, approver, reason, token}` | `{status:"rejected"}` | `APPROVAL_TOKEN_INVALID` |
| `historico_regra` | R | `{rule_code, from?, to?}` | `{versions:[...]}` | `RULE_NOT_FOUND` |
| `impacto_regra` | R | `{rule_code, depth=2}` | `{direct:[...], transitive:[...]}` | `RULE_NOT_FOUND`, `GRAPH_UNAVAILABLE` |
| `diff_regras` | R | `{rule_code, version_a, version_b}` | `{changes:[{field,from,to}]}` | `VERSION_NOT_FOUND` |

### 6.2 Códigos de erro padronizados

```
BLOCK_NOT_PERMITTED      VALIDATION_REQUIRED
RULE_NOT_FOUND           VERSION_NOT_FOUND
APPROVAL_TOKEN_INVALID   PROPOSAL_NOT_FOUND
DB_UNAVAILABLE           GRAPH_UNAVAILABLE
EMBEDDING_UNAVAILABLE    INVALID_CONTENT
CONFLICT_DETECTED        GATE_BYPASS_ATTEMPT
```

### 6.3 Regras de segurança do servidor MCP

- Ferramentas **R** (leitura) rodam com `MCP_READONLY=true` — conexão Postgres com usuário `ro`.
- Ferramentas **W** exigem `APPROVAL_TOKEN` gerado **fora do canal do modelo** (CLI `ifabrica token issue`).
- O servidor MCP **não pode** aprovar a si mesmo; `aprovar_regra` só aceita token emitido por humano autenticado.
- Toda chamada W é auditada em `rule_audit_log`.

---

## 7. Gate executável (git hook)

### 7.1 Instalação

```bash
ifabrica install-hooks --project ./demo
```

Instala:
- `.git/hooks/pre-commit` → `ifabrica validate --staged`
- `.git/hooks/pre-push` → `ifabrica validate --range origin/main..HEAD`

### 7.2 Comportamento

| Situação | Ação | Exit |
|---|---|---|
| Sem regras relacionadas | PASS silencioso | 0 |
| Regras relacionadas, sem conflito | PASS + log | 0 |
| Conflito de baixa severidade | WARN + manifest | 0 |
| Conflito de alta severidade | BLOCK + citação da regra | 1 |
| Base indisponível | BLOCK (falha fechada) | 1 |
| `IFABRICA_BYPASS=1` | permite, mas registra `GATE_BYPASS_ATTEMPT` na auditoria | 0 |

### 7.3 Saída de exemplo (BLOCK)

```
✗ ifabrica: alteração bloqueada

Regra violada:   FIN-REFUND-001 (v3, ativa desde 2026-10-01)
Conteúdo:        "Reembolsos acima de R$ 500 exigem aprovação de gerente"
Confiança:       0.91
Manifest:        8f2c…

Para revisar a regra:  ifabrica historico FIN-REFUND-001
Para propor mudança:   ifabrica propose FIN-REFUND-001 --from-file rule.yaml
```

---

## 8. Roadmap por fase

### Fase 0 — Fundação (1–2 semanas)

**Entregáveis**
- Repositório GitHub `ifabrica-business-rules` com licença MIT e `README` inicial.
- `docker-compose.yml` com Postgres 16 + pgvector e Neo4j Community 5.
- Migração SQL inicial (`001_init.sql`) com as 5 tabelas e índices.
- Esqueleto do servidor MCP em Python (`FastMCP`) com `consultar_regras`.
- CLI `ifabrica` com subcomandos `install-hooks`, `validate`, `historico`.
- Script `install.sh` / `uvx ifabrica-business-rules-mcp` funcional.

**Critérios de aceite**
- `docker compose up` sobe ambos os bancos; `psql` e `cypher-shell` respondem.
- `ifabrica consultar_regras --query "reembolso"` retorna resultado via MCP em modo stdio.
- `ifabrica install-hooks --project ./demo` instala hooks num repositório-exemplo.

### Fase 1 — MVP funcional (3–4 semanas)

**Entregáveis**
- Recuperação Temporal RAG completa (pré-filtro + híbrida + rerank).
- `validar_alteracao` com regras declarativas (`condition`/`action`/`exceptions`).
- Fluxo `propor_regra` → `aprovar_regra` / `rejeitar_regra` via CLI.
- Gate em `pre-commit` e `pre-push` com saídas coloridas e manifestos.
- Projeto-exemplo público: e-commerce fictício com ~15 regras (frete, desconto, cancelamento, devolução).
- Documentação de uso com **Claude Code**, **Cursor** e **Grok Build** (config MCP + exemplos).
- Testes de integração do gate (valid/invalid/bypass).

**Critérios de aceite**
- Commit com alteração que viola regra ativa é bloqueado, citando versão e hash.
- Regra alterada via `propose` + `approve` gera nova versão; histórico preserva a anterior com `valid_to`.
- Consulta `as_of` retorna versão correta para qualquer data do histórico.
- Manifest gravado em cada validação (PASS/WARN/BLOCK).
- 3 clientes (Claude Code, Cursor, Grok Build) conectam e executam `validar_alteracao`.

### Fase 2 — Grafo e impacto (2–3 semanas)

**Entregáveis**
- Sincronização Postgres → Neo4j acionada por `aprovar_regra`.
- `impacto_regra` com profundidade configurável.
- Detecção de conflito via grafo (`OVERRIDES` + `CONFLICTS_WITH`).
- `diff_regras` com diff estruturado e diff em linguagem natural.
- Suporte a **VS Code** e **Codex** (config MCP).
- Métricas de drift: regras nunca consultadas, expiradas, duplicadas.

**Critérios de aceite**
- Alterar regra-base dispara WARN em regras dependentes no gate.
- `impacto_regra` retorna transitivamente em ≤ 200 ms para 1k regras.
- VS Code e Codex validam no projeto-exemplo.

### Fase 3 — Governança e escala (contínuo)

**Entregáveis**
- Pipeline de promoção `sandbox → staging → production` por versão de contexto.
- Rollback por versão de regra (`ifabrica rollback RULE --to v2`).
- Publicação de imagens no GHCR (`ghcr.io/ifabrica/business-rules-mcp`).
- Documentação de self-hosting e hardening.
- Auditoria de licenças no CI (`pip-licenses`).

**Critérios de aceite**
- Rollback funcional com auditoria.
- `docker pull` + `docker compose up` em ambiente limpo conforme README.

---

## 9. Estrutura do repositório

```
ifabrica-business-rules/
├── README.md
├── LICENSE                              # MIT
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
├── docker-compose.yml
├── pyproject.toml
├── docs/
│   ├── PLAN.md                          # este documento
│   ├── ARCHITECTURE.md
│   ├── DATA_MODEL.md
│   ├── MCP_CONTRACT.md
│   ├── GATE.md
│   ├── CLIENTS/
│   │   ├── claude-code.md
│   │   ├── cursor.md
│   │   └── grok-build.md
│   └── ADR/
│       ├── 0001-python-fastmcp.md
│       ├── 0002-neo4j-from-start.md
│       └── ...
├── src/ifabrica/
│   ├── __init__.py
│   ├── mcp_server.py                    # FastMCP: registro das tools
│   ├── tools/                           # implementações das 8 ferramentas
│   ├── retrieval/
│   │   ├── temporal_filter.py
│   │   ├── hybrid_search.py
│   │   └── reranker.py
│   ├── storage/
│   │   ├── postgres.py
│   │   ├── neo4j.py
│   │   └── migrations/001_init.sql
│   ├── embeddings/
│   │   ├── fastembed_provider.py
│   │   └── api_provider.py
│   ├── cli/
│   │   ├── main.py                      # ifabrica
│   │   ├── hooks.py                     # install-hooks
│   │   └── commands/{validate,historico,propose,approve,rollback}.py
│   ├── gate/
│   │   ├── pre_commit.py
│   │   └── pre_push.py
│   └── manifest/
│       └── recorder.py
├── examples/
│   └── ecommerce-demo/                  # projeto-exemplo da Fase 1
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
├── scripts/
│   ├── install-hooks.sh
│   └── seed-demo.py
└── .github/workflows/
    ├── ci.yml
    └── license-audit.yml
```

---

## 10. Stack fixa

| Camada | Tecnologia |
|---|---|
| Linguagem | Python 3.11+ |
| Servidor MCP | `FastMCP` (Python) |
| Verdade | PostgreSQL 16 + `pgvector` |
| Grafo | Neo4j Community 5 |
| Embeddings | `FastEmbed` (ONNX) local por padrão; API (OpenAI/Voyage) via `IFABRICA_EMBEDDING_PROVIDER=api` |
| Reranker | `bge-reranker-base` via FastEmbed (opcional, ligado por config) |
| CLI | `typer` + `rich` |
| Config | `pydantic-settings` (env vars `IFABRICA_*`) |
| Testes | `pytest` + `testcontainers` |
| Distribuição | Docker Compose + `uvx` |
| CI | GitHub Actions (test, lint, license-audit) |
| Licença | MIT |

---

## 11. Riscos e mitigações

| Risco | Severidade | Mitigação |
|---|---|---|
| Agente ignora o MCP e commita direto | Alta | Gate em git hook (universal); `GATE_BYPASS` auditado |
| Contexto obsoleto acumulado | Alta | Pré-filtro temporal obrigatório; alerta de regras expiradas |
| Falsos bloqueios por regra ambígua | Média | Severidade configurável; WARN por padrão para confiança < 0.75 |
| Embedding indisponível | Média | Fallback BM25; degradação registrada no manifest |
| Complexidade operacional (2 bancos) | Média | Docker Compose único; healthchecks; scripts de reset |
| Licenciamento de dependências | Média | `pip-licenses` no CI; bloqueio de AGPL no núcleo |
| Autoaprovação pelo agente | Alta | Token de aprovação emitido fora do canal do modelo |
| Deriva entre Postgres e Neo4j | Baixa | Sincronização idempotente; comando `ifabrica sync-graph --check` |

---

## 12. Licenciamento e governança open-source

- **Licença**: MIT.
- **Dependências**: apenas MIT/Apache-2.0/BSD; auditoria obrigatória no CI.
- **Contribuição**: `CONTRIBUTING.md` com DCO (Developer Certificate of Origin), conventional commits, PR template e checklist de testes.
- **Versionamento**: SemVer; `0.x` durante Fases 0–1, `1.0` ao fim da Fase 2.
- **Governança**: mantenedor único na v1, com caminho documentado para co-maintainers.
- **Segurança**: `SECURITY.md` com canal de divulgação responsável.

---

## 13. Referências de design

- **Temporal RAG** — filtragem por vigência antes do ranking semantico.
- **ContextCov** — guardrails executáveis (AST + shims + validadores) superam instruções passivas.
- **semgate / Covenant** — intercepção de ações propostas e verificação de resultados.
- **precedent-ai** — aprovação humana obrigatória e gate determinístico.
- **rule-repository / context-vault-ai** — combinação Postgres + Neo4j para regras auditáveis.
- **teukhos / coding-tools-mcp** — registro automático de servidores MCP em múltiplos clientes.

---

## 14. Próximos passos imediatos

1. Criar o repositório GitHub com `LICENSE` (MIT), `README` inicial e `docs/PLAN.md` (este documento).
2. Abrir issues/epics correspondentes às Fases 0, 1 e 2.
3. Implementar a Fase 0 (schema + `docker-compose` + esqueleto MCP + CLI).
4. Definir as 15 regras iniciais do `examples/ecommerce-demo`.
5. Configurar CI com `pytest`, `ruff`, `mypy` e `pip-licenses`.

---

**Documento fechado.** Todas as decisões críticas e secundárias estão registradas nas ADRs (Seção 3). Mudanças futuras devem gerar novas ADRs em `docs/ADR/`.
