-- 001_init.sql — schema inicial (Fase 0/1)
-- Fonte de verdade: PostgreSQL 16 + pgvector.
-- Notas de design (ver docs/DATA_MODEL.md e docs/ADR/0013-status-vs-vigencia.md):
--   * rule_versions é append-only; cada linha é uma versão imutável de uma regra.
--   * search_vector (tsvector) e approval_tokens foram adicionados ao schema do plano
--     para viabilizar BM25 (Seção 4.3) e tokens de aprovação de uso único (Seção 6.3).

CREATE EXTENSION IF NOT EXISTS vector;

-- Identidade estável da regra
CREATE TABLE IF NOT EXISTS business_rules (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  code        TEXT UNIQUE NOT NULL,          -- ex.: FIN-REFUND-001
  domain      TEXT NOT NULL,                 -- ex.: financeiro, frete, rh
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Versões imutáveis (append-only)
CREATE TABLE IF NOT EXISTS rule_versions (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  rule_id           UUID NOT NULL REFERENCES business_rules(id),
  version           INT  NOT NULL,
  content           JSONB NOT NULL,          -- regra estruturada (condition/action/exceptions)
  natural_language  TEXT  NOT NULL,
  embedding         VECTOR(768),
  search_vector     tsvector GENERATED ALWAYS AS (
    to_tsvector(
      'portuguese'::regconfig,
      coalesce(natural_language, '') || ' ' || coalesce(content::text, '')
    )
  ) STORED,
  valid_from        TIMESTAMPTZ NOT NULL,
  valid_to          TIMESTAMPTZ,             -- NULL = vigente
  transaction_time  TIMESTAMPTZ NOT NULL DEFAULT now(),
  author            TEXT NOT NULL,
  status            TEXT NOT NULL CHECK (status IN
                      ('draft','proposed','approved','active','superseded','rejected')),
  source_ref        TEXT,                    -- commit, ticket, PR
  content_hash      TEXT NOT NULL,           -- SHA-256 do conteúdo canônico
  UNIQUE (rule_id, version)
);

-- Fila de aprovação
CREATE TABLE IF NOT EXISTS rule_approvals (
  proposal_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  rule_id          UUID NOT NULL REFERENCES business_rules(id),
  proposed_version INT NOT NULL,
  justification    TEXT NOT NULL,
  approver         TEXT,                     -- NULL até aprovação/rejeição
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  approved_at      TIMESTAMPTZ,
  rejected_at      TIMESTAMPTZ,
  rejection_reason TEXT,
  UNIQUE (rule_id, proposed_version)
);

-- Manifest de decisão (o que o agente sabia quando decidiu)
CREATE TABLE IF NOT EXISTS validation_manifests (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  query_hash  TEXT NOT NULL,
  context     JSONB NOT NULL,                -- descrição + arquivos afetados + flags de degradação
  rules_used  JSONB NOT NULL,                -- [{code, version, content_hash}]
  decision    TEXT NOT NULL CHECK (decision IN ('PASS','WARN','BLOCK')),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Auditoria imutável
CREATE TABLE IF NOT EXISTS rule_audit_log (
  id          BIGSERIAL PRIMARY KEY,
  entity      TEXT NOT NULL,                 -- 'rule_version' | 'proposal' | 'manifest' | 'token' | 'gate'
  entity_id   UUID NOT NULL,
  action      TEXT NOT NULL,                 -- 'created' | 'approved' | 'blocked' | 'gate_bypass_attempt' | ...
  actor       TEXT NOT NULL,
  payload     JSONB,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Tokens de aprovação (emitidos via CLI fora do canal do modelo; armazenamos só o hash)
CREATE TABLE IF NOT EXISTS approval_tokens (
  id          UUID NOT NULL DEFAULT gen_random_uuid() UNIQUE,
  token_hash  TEXT PRIMARY KEY,              -- SHA-256 do token em claro
  approver    TEXT NOT NULL,
  issued_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at  TIMESTAMPTZ NOT NULL,
  used_at     TIMESTAMPTZ,
  used_for    UUID
);

-- Índices críticos
CREATE INDEX IF NOT EXISTS idx_rule_versions_temporal
  ON rule_versions (rule_id, valid_from, valid_to);
CREATE INDEX IF NOT EXISTS idx_rule_versions_embedding
  ON rule_versions USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
CREATE INDEX IF NOT EXISTS idx_rule_versions_search
  ON rule_versions USING gin (search_vector);
CREATE INDEX IF NOT EXISTS idx_rule_versions_lookup
  ON rule_versions (status, valid_from, valid_to);
CREATE UNIQUE INDEX IF NOT EXISTS uq_rule_versions_one_active
  ON rule_versions (rule_id) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_validation_manifests_created
  ON validation_manifests (created_at);
CREATE INDEX IF NOT EXISTS idx_validation_manifests_decision
  ON validation_manifests (decision);
CREATE INDEX IF NOT EXISTS idx_rule_approvals_pending
  ON rule_approvals (rule_id, proposed_version) WHERE approved_at IS NULL AND rejected_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_audit_entity
  ON rule_audit_log (entity, entity_id);
CREATE INDEX IF NOT EXISTS idx_approval_tokens_expires
  ON approval_tokens (expires_at);
