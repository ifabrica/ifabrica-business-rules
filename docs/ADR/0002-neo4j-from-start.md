# ADR-0002 — Neo4j desde a v1

- **Status**: aceita (consumo na Fase 1; sincronização completa na Fase 2)
- **Data**: 2026-12-19
- **Contexto do plano**: ADR-02 (`docs/PLAN.md` §3)

## Contexto

Regras de negócio não vivem isoladas: uma regra de reembolso pode depender de uma regra de pagamento, sobrescrever outra em certas condições ou conflitar com uma terceira. O plano exige consultas de impacto (diretas e transitivas) com profundidade configurável e, na Fase 2, detecção de conflitos via grafo (`OVERRIDES` + `CONFLICTS_WITH`) com meta de ≤ 200 ms para 1k regras. Essas consultas são naturalmente de travessia de grafo, custosas e pouco expressivas em SQL recursivo quando o modelo de relacionamentos cresce.

## Decisão

Adotar **Neo4j Community 5** como armazenamento de grafo desde a v1, junto ao PostgreSQL (fonte de verdade):

- O **PostgreSQL continua sendo a fonte de verdade** para regras, versões, propostas, tokens, manifestos e auditoria.
- O Neo4j mantém o grafo de dependências com os rótulos `:Rule`, `:Concept`, `:Domain` e os relacionamentos `DEPENDS_ON`, `OVERRIDES`, `CONFLICTS_WITH`, `APPLIES_TO`, `BELONGS_TO` (propriedades `since_version`, `condition`, `reason`, `valid_to`).
- O `docker-compose.yml` sobe o Neo4j (`neo4j:5-community`, portas `7688` Bolt e `7475` HTTP, healthcheck via `cypher-shell`) desde o início, para que o ambiente e a configuração (`IFABRICA_NEO4J_*`) existam antes da Fase 2.
- **Estado na Fase 1**: `impacto_regra` (MCP/CLI) já executa consultas parametrizadas de dependências diretas e transitivas (profundidade limitada a 1..5), retornando `GRAPH_UNAVAILABLE` se o Neo4j estiver inacessível. A sincronização Postgres → Neo4j (disparada por `aprovar_regra`, idempotente via `MERGE`) e a detecção de conflitos pelo grafo ficam para a Fase 2. O grafo não é populado automaticamente na Fase 1.

## Alternativas consideradas

| Alternativa | Prós | Por que não |
|---|---|---|
| Apenas PostgreSQL com `WITH RECURSIVE` | Uma peça de infraestrutura a menos | Consultas de impacto e conflito ficam complexas e tendem a degradar com muitas relações; o plano já previa Neo4j e a stack fixa da v1 o inclui. |
| Adiar o Neo4j para a Fase 2 | Menos containers na Fase 0/1 | O critério de aceite e a arquitetura-alvo preveem o grafo desde a v1; adiar exigiria mudar Compose, configuração, contrato de `impacto_regra` e testes depois. |
| Banco de grafo embutido (ex.: Kùzu, SQLite + grafo) | Sem container extra | Ecossistema e ferramenta de inspeção menos consolidados; o plano pede Neo4j Community 5 e o Compose único já resolve a operação. |
| Grafos derivados sob demanda direto das regras (sem persistência) | Sem sincronização | Perde consultas históricas e a capacidade de armazenar relações que não são dedutíveis do conteúdo declarativo (ex.: `CONFLICTS_WITH` com `reason`). |

## Consequências

**Positivas**

- Consultas de impacto usam travessia nativa (`-[:DEPENDS_ON|OVERRIDES|CONFLICTS_WITH*1..depth]-`), simples de manter e rápidas em grafos de centenas/milhares de regras.
- O ambiente de desenvolvimento já valida conectividade e credenciais desde a Fase 0; o teste de `GRAPH_UNAVAILABLE` é possível hoje.
- A separação de responsabilidades é clara: Postgres responde por verdade, histórico, integridade e auditoria; Neo4j por relações e impacto.
- O modelo suporta versões históricas (`valid_to` nas relações/nós) sem duplicar a verdade no grafo.

**Negativas / mitigadas**

- **Complexidade operacional de dois bancos**: mitigada por um único `docker-compose.yml` com healthchecks, portas remapeadas (`5433`, `7688`, `7475`) para evitar conflitos com instâncias locais e scripts de instalação.
- **Risco de deriva Postgres ↔ Neo4j**: assumido explicitamente; a sincronização da Fase 2 deve ser idempotente (`MERGE`) e acionada na aprovação, com verificação de consistência prevista (`sync-graph --check`).
- **`impacto_regra` vazio na Fase 1** se o grafo não for populado manualmente: documentado no contrato e no README; a ferramenta devolve `direct: []`, `transitive: []` sem erro quando a regra existe no Postgres, e `GRAPH_UNAVAILABLE` quando o Neo4j não responde.
- **Injeção em Cypher**: a profundidade é convertida para inteiro e limitada a 1..5 antes de entrar na consulta; o código da regra é sempre parâmetro (`$code`).
- Licença: Neo4j Community é GPLv3 para o servidor, mas é usado como **serviço separado** (container), não linkado ao código MIT; o driver Python `neo4j` é Apache-2.0.

## Referências

- Código: `src/ifabrica/storage/neo4j.py`, `src/ifabrica/tools/impacto.py`, `docker-compose.yml`.
- Documentos: [DATA_MODEL.md](../DATA_MODEL.md) (seção Neo4j), [MCP_CONTRACT.md](../MCP_CONTRACT.md) (`impacto_regra`), `docs/PLAN.md` §5.2.
