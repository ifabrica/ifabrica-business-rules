# ADR-0001 — Python 3.11+ com FastMCP no servidor

- **Status**: aceita
- **Data**: 2026-12-19
- **Contexto do plano**: ADR-01 (`docs/PLAN.md` §3)

## Contexto

O núcleo do projeto é um servidor MCP que precisa: (a) expor ferramentas com validação de entrada e saída, anotações e erros padronizados; (b) compartilhar o mesmo código com um CLI e com os hooks git; (c) integrar-se de forma natural a bancos PostgreSQL/pgvector, Neo4j e modelos de embedding locais (ONNX); (d) ser distribuído via `uvx` e Docker Compose sem fricção; (e) manter dependências permissivas (MIT/Apache-2.0/BSD).

## Decisão

Implementar o `ifabrica-business-rules` em **Python 3.11+** (`requires-python = ">=3.11"`), usando:

- **FastMCP** (`fastmcp>=2.10,<4`) para o servidor e o registro das ferramentas;
- **Pydantic v2** e **pydantic-settings** para contratos e configuração `IFABRICA_*`;
- **Typer + Rich** para o CLI `ifabrica`;
- **psycopg 3** com **pgvector** para o PostgreSQL;
- **FastEmbed** (ONNX Runtime) para embeddings/reranker locais, com provider HTTP opcional;
- **uv / uvx** como gerenciador de ambiente e forma de execução sem instalação global.

O CLI é um **cliente MCP stdio**: cada comando abre uma sessão com `ifabrica.mcp_server` (por padrão `sys.executable -m ifabrica.mcp_server`), de modo que as regras de negócio, a proveniência e o comportamento fail-closed valem igualmente para agentes e para o gate.

## Alternativas consideradas

| Alternativa | Prós | Por que não |
|---|---|---|
| TypeScript/Node.js com `@modelcontextprotocol/sdk` | Ecossistema MCP nativo, tipagem forte | Stack de ML/RAG local (ONNX, tokenizadores, FastEmbed) e integração com Postgres/Neo4j é mais madura em Python; o plano já definia Python 3.11+ e `uvx`. |
| Go/Rust com SDK MCP | Binário único, baixo consumo | Ecossistema de embeddings/reranker locais e iteração mais lenta; não havia requisito de binário nativo na v1. |
| SDK MCP de baixo nível (`mcp` puro) sem FastMCP | Menos dependências | Exigiria reimplementar validação de schema, `structuredContent`, anotações e transporte HTTP; FastMCP já entrega isso com Pydantic. |
| Servidor apenas HTTP | Compartilhável em rede | Clientes locais (Claude Code, Cursor, Grok Build) e o CLI funcionam melhor com stdio (sem portas/autenticação de rede); HTTP permanece disponível como opção explícita (`--transport http`). |

## Consequências

**Positivas**

- Um único pacote fornece servidor MCP, CLI, gate e carga de dados; as mesmas funções (`tools/*`) são testadas via MCP e chamadas diretas.
- `uvx --from <repo> ifabrica-business-rules-mcp` e `uv sync --extra dev` dão onboarding rápido; o `uv.lock` fixa as versões.
- FastMCP propaga erros como `ToolError("CODIGO: mensagem")`, mantendo o contrato de códigos da Seção 6.2 do plano; `structuredContent` devolve os objetos JSON já produzidos pelas ferramentas.
- Pydantic valida o conteúdo declarativo (schema fechado) e a configuração por ambiente.

**Negativas / mitigadas**

- Python traz dependências transitivas LGPL/MPL (psycopg, certifi, pathspec, tqdm): tratadas com exceções explícitas e justificadas em `scripts/check_licenses.py`, auditadas no CI (`license-audit.yml`).
- FastEmbed baixa um modelo ONNX no primeiro uso (requer rede/cache): mitigado com `IFABRICA_EMBEDDING_PROVIDER=disabled`, fallback automático para BM25 (`embedding_unavailable: true`) e `--no-embed` no seed; o cache pode ser controlado por `IFABRICA_EMBEDDING_CACHE_DIR`.
- Processo Python por sessão MCP tem custo de inicialização maior que um binário: aceitável para uso em editor/hooks; o servidor HTTP pode ser mantido vivo para cenários de maior volume.

## Referências

- Código: `src/ifabrica/mcp_server.py`, `src/ifabrica/cli/mcp_client.py`, `pyproject.toml`.
- Documentos: [ARCHITECTURE.md](../ARCHITECTURE.md), [MCP_CONTRACT.md](../MCP_CONTRACT.md).
