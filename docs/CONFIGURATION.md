# Configuração detalhada

Guia de referência para todas as variáveis de ambiente do `ifabrica-business-rules`: quem lê cada uma, onde definir, valores padrão, como o Docker Compose se relaciona com a configuração da aplicação e receitas prontas para os cenários mais comuns.

> Arquivo-modelo comentado: [`.env.example`](../.env.example). Copie para `.env` e ajuste.

## 1. Como a configuração é carregada

Há **dois lugares distintos** que leem variáveis `IFABRICA_*`:

| Quem lê | Onde lê | Quais variáveis |
|---|---|---|
| **Aplicação** (CLI `ifabrica` e servidor MCP) | Ambiente do processo + arquivo `.env` no **diretório de trabalho atual** (via `pydantic-settings`, classe `Settings` em `src/ifabrica/config.py`) | `IFABRICA_DATABASE_URL`, embeddings, recuperação, Neo4j, tokens etc. |
| **Docker Compose** | Ambiente do processo + arquivo `.env` no **diretório do projeto Compose** (onde está o `docker-compose.yml` ou `--project-directory`) | `IFABRICA_PG_*`, `IFABRICA_NEO4J_AUTH`, `IFABRICA_NEO4J_*_PORT` (apenas para interpolar o `docker-compose.yml`) |

Consequências práticas:

1. **Precedência na aplicação:** variável de ambiente do processo > `.env` do diretório atual > valor padrão no código. Flags de CLI (ex.: `--as-of`, `--limit`, `--domain`) não vêm do `.env`.
2. **O `.env` precisa estar no diretório de trabalho.** `uv run ifabrica ...` executado na raiz do repositório lê o `.env` da raiz. Se você rodar o CLI de outro diretório, o `.env` lido será o desse outro diretório (ou nenhum). Para usar o `.env` da raiz do projeto, rode a partir dela (`cd /caminho/do/repo`, ou `uv run --directory /caminho/do/repo ifabrica ...`, que muda o diretório de trabalho). `uv --project /caminho/do/repo run ...` aponta apenas para o ambiente Python e mantém o diretório atual — útil justamente quando o `.env` deve vir do repositório-alvo (ex.: hooks em outro projeto). Alternativamente, exporte as variáveis no ambiente.
3. **O `.env` não é exportado para subprocessos.** O `pydantic-settings` lê o arquivo apenas para os campos de `Settings`. Variáveis lidas diretamente de `os.environ` **não funcionam se colocadas só no `.env`** (veja a tabela abaixo).
4. **Clientes MCP gráficos** (Claude Code, Cursor, Grok Build) podem não carregar o `.env` do repositório nem usar o diretório do projeto como CWD. Por isso, nos docs de clientes a configuração vai no bloco `env` do JSON do servidor MCP. O CLI, ao iniciar o servidor MCP, passa o ambiente do processo e usa o diretório atual como CWD.
5. **Hooks git:** o git executa `pre-commit` e `pre-push` com o diretório de trabalho na raiz do repositório. Logo, um `.env` na raiz do repositório-alvo funciona para o gate (ver [GATE.md](GATE.md)).
6. **Docker Compose não injeta seu `.env` nos containers.** Ele usa as variáveis apenas para substituir `${...}` no `docker-compose.yml`. Os valores dentro dos containers vêm de `environment:` (ex.: `POSTGRES_USER`, `NEO4J_AUTH`). O `.env` da aplicação e o `.env` do Compose podem ser o mesmo arquivo (é o padrão do projeto), mas cada lado só enxerga as variáveis que lhe interessam.

### Variáveis que NÃO são lidas do `.env`

| Variável | Por que | Como definir |
|---|---|---|
| `IFABRICA_APPROVAL_TOKEN` | O CLI lê de `os.environ`/`--token` | Exporte no ambiente **apenas** no comando de `approve`/`reject`, ou passe `--token`. Nunca coloque no `.env` nem no `env` de cliente MCP. |
| `IFABRICA_BYPASS` | O gate lê de `os.environ` | Use de forma pontual: `IFABRICA_BYPASS=1 git commit ...` (não persiste no `.env`). |
| `IFABRICA_MCP_TRANSPORT` | O entrypoint do servidor lê de `os.environ` antes de carregar `Settings` | Exporte no ambiente do processo do servidor (`IFABRICA_MCP_TRANSPORT=http ifabrica-business-rules-mcp`) ou use a flag `--transport http`. O CLI cliente sempre fala stdio. |

### Como conferir a configuração efetiva

```bash
# 1) O que o Compose entendeu (portas publicadas, credenciais iniciais dos containers):
docker compose config

# 2) O que a aplicação entendeu (confirma conexão e mostra a URL com a senha mascarada):
uv run ifabrica db migrate --json

# 3) Ver as configurações carregadas de Settings (sem expor segredos):
uv run python - <<'PY'
from ifabrica.config import Settings
s = Settings()
print(s.model_dump(exclude={"database_url", "readonly_database_url", "neo4j_password", "embedding_api_key"}))
PY
```

## 2. Docker Compose

O arquivo [`docker-compose.yml`](../docker-compose.yml) sobe dois serviços, ambos com healthcheck:

| Serviço | Imagem | Container | Porta no host (padrão) | Porta no container | Volume |
|---|---|---|---|---|---|
| `postgres` | `pgvector/pgvector:pg16` | `ifabrica-postgres` | `5433` | `5432` | `pgdata` (`ifabrica-business-rules_pgdata`) |
| `neo4j` | `neo4j:5-community` | `ifabrica-neo4j` | `7688` (Bolt) / `7475` (HTTP) | `7687` / `7474` | `neo4jdata` (`ifabrica-business-rules_neo4jdata`) |

As portas padrão do host foram deslocadas (`5433`, `7688`, `7475`) para não conflitar com instalações locais de PostgreSQL (`5432`) e Neo4j (`7687`/`7474`). O Neo4j não é necessário na Fase 1; para subir só o banco relacional use `docker compose up -d postgres`.

### 2.1 Variáveis do Compose x variáveis da aplicação

O `docker-compose.yml` usa valores padrão (`${VAR:-default}`) que **já combinam** com os padrões da aplicação. Só é preciso mexer neles se você quiser mudar portas ou credenciais — e, nesse caso, os dois lados precisam ser atualizados juntos, porque o Compose não altera a URL que a aplicação usa.

| Variável (Compose) | Default | O que controla no container | Contraparte na aplicação (atualize junto) |
|---|---|---|---|
| `IFABRICA_PG_USER` | `ifabrica` | Usuário criado na inicialização do Postgres | Usuário em `IFABRICA_DATABASE_URL` (e em `IFABRICA_READONLY_DATABASE_URL`, se usar outro banco/usuário) |
| `IFABRICA_PG_PASSWORD` | `ifabrica` | Senha do usuário criado na inicialização | Senha em `IFABRICA_DATABASE_URL` (com percent-encoding) |
| `IFABRICA_PG_DB` | `ifabrica` | Nome do banco criado na inicialização | Nome do banco em `IFABRICA_DATABASE_URL` |
| `IFABRICA_PG_PORT` | `5433` | Porta **do host** mapeada para `5432` no container | Porta em `IFABRICA_DATABASE_URL` |
| `IFABRICA_NEO4J_AUTH` | `neo4j/ifabrica-dev` | Login/senha inicial do Neo4j (`usuario/senha`; senha com 8+ caracteres) | `IFABRICA_NEO4J_USER` e `IFABRICA_NEO4J_PASSWORD` |
| `IFABRICA_NEO4J_BOLT_PORT` | `7688` | Porta Bolt no host (mapeada para `7687`) | Porta em `IFABRICA_NEO4J_URL` |
| `IFABRICA_NEO4J_HTTP_PORT` | `7475` | Porta HTTP do Neo4j Browser (mapeada para `7474`) | Nenhuma (só uso manual no navegador) |

> **Atenção:** `IFABRICA_PG_USER`, `IFABRICA_PG_PASSWORD`, `IFABRICA_PG_DB` e `IFABRICA_NEO4J_AUTH` só têm efeito quando o volume é **criado pela primeira vez**. Em volumes existentes, alterar essas variáveis não muda o usuário/senha do banco já inicializado. Para aplicar em desenvolvimento, recrie o volume com `docker compose down -v` (isso **apaga** os dados) e suba de novo; depois rode `db migrate` e `db seed`.

### 2.2 Receita: mudar portas do host

Exemplo: Postgres em `15433`, Neo4j Bolt em `17688` e Neo4j HTTP em `17475`.

```dotenv
# .env
IFABRICA_PG_PORT=15433
IFABRICA_NEO4J_BOLT_PORT=17688
IFABRICA_NEO4J_HTTP_PORT=17475

IFABRICA_DATABASE_URL=postgresql://ifabrica:ifabrica@localhost:15433/ifabrica
IFABRICA_NEO4J_URL=bolt://localhost:17688
```

```bash
docker compose up -d          # recria os containers com as novas portas (volumes preservados)
docker compose ps             # aguarde "healthy"
uv run ifabrica db migrate    # confirma que a aplicação conecta na nova porta
```

Se a porta já estiver em uso, o Docker falha com `port is already allocated` / `address already in use`. Descubra quem está usando com `lsof -i :<porta>` (macOS/Linux) e escolha outra.

### 2.3 Receita: mudar usuário, senha ou nome do banco

```dotenv
# .env
IFABRICA_PG_USER=minha_empresa
IFABRICA_PG_PASSWORD=troque-esta-senha
IFABRICA_PG_DB=regras
IFABRICA_DATABASE_URL=postgresql://minha_empresa:troque-esta-senha@localhost:5433/regras
```

```bash
docker compose down -v        # ATENÇÃO: apaga os volumes pgdata e neo4jdata
docker compose up -d
docker compose ps             # aguarde "healthy"
uv run ifabrica db migrate
uv run ifabrica db seed examples/ecommerce-demo/rules
```

Se a senha tiver caracteres especiais (`@`, `:`, `/`, `#`, `%`, `?`, `&`), codifique-os na URL. Exemplo:

```bash
python -c 'import urllib.parse; print(urllib.parse.quote("p@ss:w/rd#1", safe=""))'
# p%40ss%3Aw%2Frd%231
```

### 2.4 Receita: mudar credenciais do Neo4j

```dotenv
# .env
IFABRICA_NEO4J_AUTH=neo4j/uma-senha-forte-123
IFABRICA_NEO4J_USER=neo4j
IFABRICA_NEO4J_PASSWORD=uma-senha-forte-123
```

Em um volume Neo4j já existente, a senha inicial não é reaplicada. Em desenvolvimento, recrie o volume (`docker compose down -v`); alternativamente, altere a senha do usuário no banco:

```bash
docker compose exec neo4j cypher-shell -u neo4j -p ifabrica-dev \
  "ALTER CURRENT USER SET PASSWORD FROM 'ifabrica-dev' TO 'uma-senha-forte-123'"
```

### 2.5 Receita: mudar credenciais/volume e resetar o ambiente local

```bash
# Parar sem perder dados
docker compose down

# Parar e apagar TODOS os dados (Postgres + Neo4j); na próxima subida o volume é recriado
docker compose down -v

# Subir só o Postgres (Fase 1 não exige Neo4j)
docker compose up -d postgres
docker compose up -d neo4j       # quando precisar do grafo

# Status e logs
docker compose ps
docker compose logs -f postgres
docker compose logs -f neo4j

# Acesso direto ao Postgres
docker compose exec postgres psql -U ifabrica -d ifabrica
docker compose exec postgres psql -U ifabrica -d ifabrica -c "SELECT extname FROM pg_extension;"
# Deve listar "vector" entre as extensões.

# Backup e restauração do Postgres
docker compose exec -T postgres pg_dump -U ifabrica -d ifabrica > backup.sql
cat backup.sql | docker compose exec -T postgres psql -U ifabrica -d ifabrica
```

O `docker-compose.yml` monta `src/ifabrica/storage/migrations/001_init.sql` em `/docker-entrypoint-initdb.d/` **somente na criação inicial do volume**. Em volumes já existentes, use sempre `uv run ifabrica db migrate` — é idempotente (registra as migrações aplicadas em `schema_migrations`). O `001_init.sql` usa `IF NOT EXISTS`, então conviver com o mount e com `db migrate` é seguro.

O Neo4j Browser fica em `http://localhost:7475` (ou a porta definida em `IFABRICA_NEO4J_HTTP_PORT`), com usuário `neo4j` e a senha de `IFABRICA_NEO4J_AUTH`.

### 2.6 Exposição de rede, múltiplos checkouts e uso de banco externo

- **Exposição de rede:** o Compose publica portas em todas as interfaces (`0.0.0.0`), como é comum em desenvolvimento. Em máquinas compartilhadas, prefira restringir o bind ao loopback editando as portas no `docker-compose.yml`, por exemplo `"127.0.0.1:${IFABRICA_PG_PORT:-5433}:5432"`, e não exponha `5433`/`7688`/`7475` em redes não confiáveis.
- **Vários checkouts na mesma máquina:** `container_name` e portas são fixos (`ifabrica-postgres`, `ifabrica-neo4j`; `5433`, `7688`, `7475`), então duas cópias do Compose ao mesmo tempo colidem em nome de container e porta. Pare a outra instância (`docker compose down`) ou ajuste nomes/portas no seu `docker-compose.yml` local.
- **Postgres/Neo4j fora do Docker:** não é obrigatório usar o Compose. Basta apontar `IFABRICA_DATABASE_URL` / `IFABRICA_NEO4J_*` para o servidor desejado e rodar `ifabrica db migrate`. Detalhes na seção 3.

## 3. PostgreSQL

Variáveis da aplicação:

| Variável | Default | Descrição |
|---|---|---|
| `IFABRICA_DATABASE_URL` | `postgresql://ifabrica:ifabrica@localhost:5433/ifabrica` | Conexão primária (leitura/escrita, migrações, manifesto, auditoria, tokens). |
| `IFABRICA_READONLY_DATABASE_URL` | — | Conexão de leitura usada pelas ferramentas R quando `IFABRICA_MCP_READONLY=true`. Se ausente, as leituras usam a URL primária. |
| `IFABRICA_MCP_READONLY` (alias `MCP_READONLY`) | `false` | Modo somente leitura do servidor MCP: bloqueia ferramentas W e evita persistir manifesto em `consultar_regras`. |
| `IFABRICA_DB_CONNECT_TIMEOUT` | `3` | Timeout de conexão em segundos. Curto de propósito: o gate falha fechado se o banco não responder. |

### 3.1 Formato da URL

```
postgresql://USUARIO:SENHA@HOST:PORTA/BANCO?parametro=valor
```

- Use `postgresql://` (ou `postgres://`). O driver é `psycopg` 3.
- `localhost` na URL significa "a máquina onde o processo roda". Se o CLI/servidor MCP estiver dentro de um container, use o nome do serviço/container (`postgres`) ou o IP/hostname correto — não `localhost`.
- **Senhas especiais:** codifique com percent-encoding (seção 2.3).
- **SSL (banco gerenciado):** adicione `?sslmode=require` (criptografa sem validar o certificado) ou `?sslmode=verify-full&sslrootcert=/caminho/ca.pem` (valida CA e hostname). Sem parâmetro, vale o padrão do libpq (`prefer`).
- **Banco gerenciado (Neon, Supabase, RDS etc.):** o servidor precisa oferecer a extensão **pgvector** e o usuário das migrações precisa de permissão para `CREATE EXTENSION IF NOT EXISTS vector` (ou peça ao DBA para habilitá-la antes). Depois rode `uv run ifabrica db migrate` e `db seed`.

### 3.2 PostgreSQL local sem Docker

Requisitos: PostgreSQL 16 com pgvector instalado, banco e usuário criados, `CREATE EXTENSION IF NOT EXISTS vector;` habilitado no banco. Depois aponte a URL para a porta local:

```dotenv
IFABRICA_DATABASE_URL=postgresql://ifabrica:ifabrica@localhost:5432/ifabrica
```

E rode `uv run ifabrica db migrate && uv run ifabrica db seed examples/ecommerce-demo/rules`. Nesse cenário você pode pular o Compose inteiro (inclusive o Neo4j, se não for usar `impacto_regra`).

### 3.3 Usuário somente leitura (recomendado para agentes)

O Compose **não** cria o usuário somente leitura automaticamente. Crie-o uma vez no banco:

```bash
docker compose exec postgres psql -U ifabrica -d ifabrica <<'SQL'
CREATE ROLE ifabrica_ro LOGIN PASSWORD 'troque-esta-senha';
GRANT CONNECT ON DATABASE ifabrica TO ifabrica_ro;
GRANT USAGE ON SCHEMA public TO ifabrica_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO ifabrica_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO ifabrica_ro;
SQL
```

Depois configure o servidor MCP (`.env` ou bloco `env` do cliente):

```dotenv
IFABRICA_READONLY_DATABASE_URL=postgresql://ifabrica_ro:troque-esta-senha@localhost:5433/ifabrica
IFABRICA_MCP_READONLY=true
```

Comportamento do modo somente leitura:

| Ferramenta / operação | Usa `READONLY_DATABASE_URL`? | Persiste dados? | Observação |
|---|---|---|---|
| `consultar_regras` | Sim | **Não** grava manifesto | Retorna `manifest_persisted: false` e um `manifest_id` efêmero (UUID). |
| `historico_regra`, `diff_regras`, `impacto_regra` | Sim (Neo4j não tem URL separada) | Não | Somente leitura. |
| `validar_alteracao` | **Não** — continua usando `IFABRICA_DATABASE_URL` | Sim: manifesto + auditoria | Se a URL primária estiver inacessível, o resultado é `BLOCK` com `DB_UNAVAILABLE` (falha fechada). Por isso a URL primária precisa continuar configurada e acessível mesmo com `IFABRICA_MCP_READONLY=true`. |
| `propor_regra`, `aprovar_regra`, `rejeitar_regra` | Não tocam o banco | — | Bloqueadas antes de qualquer acesso com `BLOCK_NOT_PERMITTED`. |
| `ifabrica token issue`, `approve`, `reject` (CLI) | Não | Sim (tabela `approval_tokens` / propostas) | O CLI usa a conexão primária; o modo read-only vale para o servidor MCP. |

Se quiser que **agentes** só consultem/validem e nunca proponham/aprovem, essa é a configuração recomendada: `IFABRICA_MCP_READONLY=true` + usuário `SELECT` apenas. A aprovação continua exigindo token humano emitido no CLI.

## 4. Neo4j

Usado por `impacto_regra` / `ifabrica impacto`. Na Fase 1 o grafo ainda não é sincronizado automaticamente com o Postgres; se o Neo4j estiver de pé e vazio, a ferramenta retorna listas vazias. Se estiver inacessível ou com credenciais erradas, retorna `GRAPH_UNAVAILABLE`.

| Variável | Default | Descrição |
|---|---|---|
| `IFABRICA_NEO4J_URL` | `bolt://localhost:7688` | Endereço Bolt (porta **do host** publicada pelo Compose, não `7687`). |
| `IFABRICA_NEO4J_USER` | `neo4j` | Usuário do grafo. |
| `IFABRICA_NEO4J_PASSWORD` | `ifabrica-dev` | Senha; deve corresponder à parte após `/` em `IFABRICA_NEO4J_AUTH`. |
| `IFABRICA_NEO4J_CONNECT_TIMEOUT` | `2.0` | Timeout de conexão em segundos. |

## 5. Embeddings e reranker

### 5.1 Provedores

| Variável | Default | Descrição |
|---|---|---|
| `IFABRICA_EMBEDDING_PROVIDER` | `auto` | `auto` \| `fastembed` \| `api` \| `disabled` (ver tabela abaixo). |
| `IFABRICA_EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` | Modelo local do FastEmbed (768 dimensões, multilíngue). |
| `IFABRICA_EMBEDDING_DIM` | `768` | Dimensão esperada dos vetores. Precisa bater com o modelo e com a coluna `rule_versions.embedding VECTOR(768)` do schema. |
| `IFABRICA_EMBEDDING_CACHE_DIR` | — | Diretório de cache do modelo baixado (usado também pelo reranker). Se vazio, o FastEmbed usa `<tmp>/fastembed_cache` (ou `FASTEMBED_CACHE_PATH`, se definido). |
| `IFABRICA_EMBEDDING_API_BASE_URL` | `https://api.openai.com/v1` | Base de API compatível com OpenAI; a aplicação chama `{base}/embeddings`. |
| `IFABRICA_EMBEDDING_API_KEY` | — | Chave Bearer; obrigatória no modo `api`. |
| `IFABRICA_EMBEDDING_API_MODEL` | `text-embedding-3-small` | Nome do modelo enviado à API. |
| `IFABRICA_EMBEDDING_API_DIM` | — | Dimensão pedida à API (`dimensions` no payload e validação da resposta). Se vazio, usa `IFABRICA_EMBEDDING_DIM`. |
| `IFABRICA_EMBEDDING_TIMEOUT` | `20` | Timeout HTTP (segundos) das chamadas ao provedor `api`. |

Modos de `IFABRICA_EMBEDDING_PROVIDER`:

| Valor | Comportamento |
|---|---|
| `auto` (default) | Tenta FastEmbed local; só cai para a API se o pacote FastEmbed não estiver importável e houver `IFABRICA_EMBEDDING_API_KEY`. |
| `fastembed` | Força o modelo ONNX local. O download ocorre no primeiro uso (precisa de internet ou cache já populado). |
| `api` | Exige `IFABRICA_EMBEDDING_API_KEY`; envia `{model, input, dimensions}` para `{base}/embeddings` e valida a dimensão da resposta. |
| `disabled` | Desliga embeddings. Busca opera só com BM25 (lexical) e as respostas registram `embedding_unavailable: true` / `retrieval_mode: "lexical"`. |

Qualquer falha de carregamento/execução do provedor (modelo ausente, sem rede, dimensão divergente, API fora) **degrada para busca lexical** e marca `embedding_unavailable: true` na resposta e no manifesto — o servidor não cai. O gate continua funcionando (a validação é determinística; embeddings só afetam a recuperação de candidatos).

### 5.2 Cache do modelo e uso offline

O FastEmbed, quando `IFABRICA_EMBEDDING_CACHE_DIR` não é informado, guarda o modelo em `fastembed_cache` dentro do diretório temporário do sistema — que pode ser limpo pelo SO. Em uso contínuo (especialmente com clientes MCP), aponte para um diretório persistente e compartilhado entre CLI e servidor:

```dotenv
IFABRICA_EMBEDDING_CACHE_DIR=/caminho/persistente/ifabrica-models
```

- **Primeiro uso:** o modelo `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` (ONNX, centenas de MB) é baixado para o cache. Para pré-baixar, rode `uv run ifabrica db seed examples/ecommerce-demo/rules --reset` com o provider habilitado.
- **Ambientes sem internet:** copie o diretório de cache de uma máquina conectada para o mesmo caminho (ou configure `IFABRICA_EMBEDDING_CACHE_DIR` para ele). Sem cache e sem rede, o sistema degrada para BM25.
- **`disabled` é o modo mais rápido para CI/testes** e para clientes MCP que não precisam de busca semântica.

### 5.3 Troca de modelo/provedor e re-seed

Os vetores ficam gravados em `rule_versions.embedding` (`VECTOR(768)`). Ao trocar o modelo de embeddings (ou sair de `disabled`/`--no-embed` para um modelo real), os vetores existentes ficam nulos ou em outro espaço vetorial — a similaridade densa deixa de fazer sentido se modelos diferentes forem misturados.

- `ifabrica db seed` é idempotente por `(rule_code, version)`: registros já existentes **não** são atualizados (`ON CONFLICT DO NOTHING`), então ele não preenche embeddings de regras já gravadas.
- Para regenerar os embeddings do projeto-exemplo: `uv run ifabrica db seed --reset` (atenção: `--reset` trunca **todas** as tabelas, incluindo propostas, tokens, manifestos e auditoria — use só em desenvolvimento/laboratório).
- Em produção, troque o modelo apenas com um plano de reindexação próprio (novo seed/migração de dados).

### 5.4 Dimensão e schema

A migração inicial cria `embedding VECTOR(768)`. O valor de `IFABRICA_EMBEDDING_DIM` (e `IFABRICA_EMBEDDING_API_DIM`, se usado) precisa ser **768** para o schema atual. Se precisar de outro modelo com dimensão diferente (ex.: 1024 ou 1536), será necessário alterar o schema (coluna e índice `idx_rule_versions_embedding`) e a configuração antes de gerar os vetores — o padrão da API `text-embedding-3-small` é compatível porque a OpenAI aceita o parâmetro `dimensions: 768`. Provedores que ignoram `dimensions` e retornam a dimensão nativa causam `EMBEDDING_UNAVAILABLE` e degradação para lexical.

### 5.5 Reranker e parâmetros de recuperação

| Variável | Default | Descrição |
|---|---|---|
| `IFABRICA_RERANK_ENABLED` | `false` | Liga o reranker cross-encoder local sobre os candidatos do RRF. Aumenta latência e exige baixar `IFABRICA_RERANKER_MODEL` (mesmo cache de `IFABRICA_EMBEDDING_CACHE_DIR`). Falhas são silenciosas e preservam a ordem do RRF. |
| `IFABRICA_RERANKER_MODEL` | `BAAI/bge-reranker-base` | Modelo do reranker. |
| `IFABRICA_RETRIEVAL_LIMIT` | `5` | Declarada em `Settings`/`.env.example`, mas **atualmente sem efeito**: o limite efetivo vem do parâmetro `limit` da ferramenta MCP (default 5) ou de `--limit` no CLI. |
| `IFABRICA_RETRIEVAL_CANDIDATES` | `50` | Candidatos por lista (lexical e densa) antes da fusão RRF em `consultar_regras`. |
| `IFABRICA_VALIDATION_CANDIDATE_LIMIT` | `100` | Candidatos avaliados por `validar_alteracao` (também usado como top-k da busca na validação). |
| `IFABRICA_RRF_K` | `60` | Constante `k` do Reciprocal Rank Fusion (`score = Σ 1/(k + rank)`). |
| `IFABRICA_MIN_CONFIDENCE` | `0.75` | Se uma violação `BLOCK` tiver confiança abaixo disso, é rebaixada para `WARN` (com `severity_downgraded: true` no motivo). |

Ordem das etapas de recuperação: pré-filtro temporal (`status IN ('active','superseded')` e janela `[valid_from, valid_to)`) → BM25 + pgvector → RRF → reranker opcional. O filtro temporal nunca é afetado por essas variáveis.

## 6. Servidor MCP e CLI

| Variável | Default | Quem lê | Descrição |
|---|---|---|---|
| `IFABRICA_MCP_TRANSPORT` | `stdio` | **Somente o entrypoint do servidor MCP** (via `os.environ`) | `stdio` \| `http`. Alternativa à flag `--transport`. Não é lida do `.env`; exporte no ambiente ou use a flag. |
| `IFABRICA_MCP_COMMAND` | — | CLI cliente (`Settings`) | Sobrescreve o comando usado pelo CLI para iniciar o servidor MCP. Vazio = `sys.executable -m ifabrica.mcp_server`. |
| `IFABRICA_MCP_CLIENT_TIMEOUT` | `90` | CLI cliente (`Settings`) | Timeout em segundos de cada chamada do CLI ao servidor MCP. Estourou → `MCP_UNAVAILABLE` (o gate bloqueia). |

### 6.1 Transporte

- **stdio (padrão):** o CLI inicia um subprocesso do servidor MCP a cada chamada, faz `initialize`, chama uma ferramenta e encerra. O subprocesso herda o ambiente do CLI (`os.environ`) e roda com o mesmo diretório de trabalho; o servidor também carrega o `.env` desse diretório.
- **HTTP (opcional):** útil para clientes que preferem URL em vez de subprocesso. Inicie o servidor manualmente:

  ```bash
  ifabrica-business-rules-mcp --transport http --host 127.0.0.1 --port 8765
  # ou: IFABRICA_MCP_TRANSPORT=http ifabrica-business-rules-mcp
  ```

  O CLI cliente (`ifabrica consultar_regras`, `ifabrica validate`, etc.) continua usando stdio e ignorando `IFABRICA_MCP_TRANSPORT`. Em HTTP, lembre-se de que o servidor roda no processo que você iniciou — as variáveis de banco/embeddings são as desse processo. Não exponha o endpoint HTTP em redes não confiáveis (não há autenticação embutida no servidor).

### 6.2 Quando usar `IFABRICA_MCP_COMMAND`

O padrão (`sys.executable -m ifabrica.mcp_server`) funciona quando o CLI e o pacote estão no mesmo ambiente Python (caso de `uv run ifabrica ...` ou de um ambiente instalado com `uv sync`). Defina `IFABRICA_MCP_COMMAND` quando:

- os hooks de outro repositório precisam iniciar o servidor a partir de um projeto/ambiente diferente;
- você moveu o virtualenv depois de instalar os hooks;
- quer usar `uvx --from /caminho/do/repo ifabrica-business-rules-mcp` como no exemplo dos clientes MCP.

Exemplos de valor (o CLI divide o comando com `shlex`; não use pipes, `&&` ou variáveis de shell):

```dotenv
IFABRICA_MCP_COMMAND=uvx --from /caminho/do/ifabrica-business-rules ifabrica-business-rules-mcp
# ou
IFABRICA_MCP_COMMAND=/caminho/do/ifabrica-business-rules/.venv/bin/ifabrica-business-rules-mcp
# ou
IFABRICA_MCP_COMMAND=uv --project /caminho/do/ifabrica-business-rules run ifabrica-business-rules-mcp
```

Se o caminho contiver espaços, use aspas dentro do valor (ex.: `uvx --from "/caminho/com espaço/repo" ...`).

### 6.3 Configuração nos clientes MCP

Os clientes (Claude Code, Cursor, Grok Build) iniciam o servidor com o `env` declarado no JSON. Como eles não leem o `.env` do repositório, declare ali o essencial (exemplo mínimo):

```json
{
  "mcpServers": {
    "ifabrica-business-rules": {
      "command": "uvx",
      "args": ["--from", "/caminho/do/ifabrica-business-rules", "ifabrica-business-rules-mcp"],
      "env": {
        "IFABRICA_DATABASE_URL": "postgresql://ifabrica:ifabrica@localhost:5433/ifabrica",
        "IFABRICA_EMBEDDING_PROVIDER": "disabled"
      }
    }
  }
}
```

- Para busca híbrida real, troque `disabled` por `auto` (ou remova a linha) e, se quiser cache persistente, inclua `"IFABRICA_EMBEDDING_CACHE_DIR": "/caminho/persistente"`.
- Para servidor somente leitura, use `"IFABRICA_MCP_READONLY": "true"` e `"IFABRICA_READONLY_DATABASE_URL"` (seção 3.3).
- Não coloque `IFABRICA_APPROVAL_TOKEN` no `env` do servidor MCP: o token de aprovação é canal humano e não deve ficar disponível ao modelo.
- Em apps gráficos, o `PATH` pode não incluir `~/.local/bin`; use caminho absoluto para `uvx` ou o executável do venv. Mais detalhes em [docs/CLIENTS](CLIENTS/claude-code.md).

## 7. Aprovação humana e gate

### 7.1 Tokens de aprovação

| Variável | Default | Descrição |
|---|---|---|
| `IFABRICA_APPROVAL_TOKEN_TTL_MINUTES` | `15` | Validade (minutos) dos novos tokens emitidos por `ifabrica token issue`. |
| `IFABRICA_APPROVAL_TOKEN` | — | Alternativa a `--token` em `ifabrica approve` / `ifabrica reject`. Lida apenas do ambiente do processo (não do `.env`); use de forma pontual e nunca exponha ao modelo/versionamento. |

Fluxo: `ifabrica token issue --approver alice [--ttl-minutes N]` imprime o token uma única vez; o banco guarda apenas o hash SHA-256 em `approval_tokens`, com `expires_at = now + TTL` e uso único. Tokens expirados, reutilizados ou de outro aprovador geram `APPROVAL_TOKEN_INVALID`.

### 7.2 Bypass auditado do gate

`IFABRICA_BYPASS` não é configuração persistente: é uma variável de ambiente do processo do comando git. Valores aceitos: `1`, `true`, `yes` (sem diferenciar maiúsculas/minúsculas).

```bash
IFABRICA_BYPASS=1 git commit -m "feat: reajuste emergencial aprovado pela diretoria"
```

Sem bypass, qualquer indisponibilidade (banco fora, MCP fora, contexto inválido) bloqueia com exit 1. Com bypass, o gate imprime aviso, sai com 0 e grava `GATE_BYPASS_ATTEMPT` na auditoria — no PostgreSQL (`rule_audit_log`) se disponível, senão em `.ifabrica/audit.log` no repositório. Detalhes em [GATE.md](GATE.md).

### 7.3 Ambiente dos hooks no repositório-alvo

`ifabrica install-hooks --project <repo>` grava o **caminho absoluto** do executável `ifabrica` em `.git/hooks/pre-commit` e `.git/hooks/pre-push`. Quando o git executa o hook, o CWD é a raiz do repositório-alvo, então:

- coloque um `.env` na raiz do repositório-alvo (e adicione `.env` ao `.gitignore`) com `IFABRICA_DATABASE_URL` e, se necessário, `IFABRICA_EMBEDDING_PROVIDER` / `IFABRICA_MCP_COMMAND`;
- ou exporte essas variáveis no ambiente onde o git roda (terminal/IDE);
- se o virtualenv do `ifabrica` for movido/removido, o caminho gravado no hook quebra (`not found` / `No module named ifabrica`): reinstale com `ifabrica install-hooks --project <repo>`.

Exemplo de `.env` em um repositório-alvo que só usa o gate:

```dotenv
IFABRICA_DATABASE_URL=postgresql://ifabrica:ifabrica@localhost:5433/ifabrica
IFABRICA_EMBEDDING_PROVIDER=disabled
```

## 8. Referência completa (resumo)

### Lidas pela aplicação (`Settings`, via ambiente ou `.env`)

| Variável | Default |
|---|---|
| `IFABRICA_DATABASE_URL` | `postgresql://ifabrica:ifabrica@localhost:5433/ifabrica` |
| `IFABRICA_READONLY_DATABASE_URL` | — |
| `IFABRICA_MCP_READONLY` / `MCP_READONLY` | `false` |
| `IFABRICA_DB_CONNECT_TIMEOUT` | `3` |
| `IFABRICA_NEO4J_URL` | `bolt://localhost:7688` |
| `IFABRICA_NEO4J_USER` | `neo4j` |
| `IFABRICA_NEO4J_PASSWORD` | `ifabrica-dev` |
| `IFABRICA_NEO4J_CONNECT_TIMEOUT` | `2.0` |
| `IFABRICA_EMBEDDING_PROVIDER` | `auto` |
| `IFABRICA_EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` |
| `IFABRICA_EMBEDDING_DIM` | `768` |
| `IFABRICA_EMBEDDING_CACHE_DIR` | — |
| `IFABRICA_EMBEDDING_API_BASE_URL` | `https://api.openai.com/v1` |
| `IFABRICA_EMBEDDING_API_KEY` | — |
| `IFABRICA_EMBEDDING_API_MODEL` | `text-embedding-3-small` |
| `IFABRICA_EMBEDDING_API_DIM` | — |
| `IFABRICA_EMBEDDING_TIMEOUT` | `20` |
| `IFABRICA_RERANK_ENABLED` | `false` |
| `IFABRICA_RERANKER_MODEL` | `BAAI/bge-reranker-base` |
| `IFABRICA_RETRIEVAL_LIMIT` | `5` (sem efeito na Fase 1) |
| `IFABRICA_RETRIEVAL_CANDIDATES` | `50` |
| `IFABRICA_VALIDATION_CANDIDATE_LIMIT` | `100` |
| `IFABRICA_RRF_K` | `60` |
| `IFABRICA_MIN_CONFIDENCE` | `0.75` |
| `IFABRICA_APPROVAL_TOKEN_TTL_MINUTES` | `15` |
| `IFABRICA_MCP_COMMAND` | — |
| `IFABRICA_MCP_CLIENT_TIMEOUT` | `90` |

### Lidas pelo Docker Compose (interpolação do `docker-compose.yml`)

| Variável | Default |
|---|---|
| `IFABRICA_PG_USER` | `ifabrica` |
| `IFABRICA_PG_PASSWORD` | `ifabrica` |
| `IFABRICA_PG_DB` | `ifabrica` |
| `IFABRICA_PG_PORT` | `5433` |
| `IFABRICA_NEO4J_AUTH` | `neo4j/ifabrica-dev` |
| `IFABRICA_NEO4J_HTTP_PORT` | `7475` |
| `IFABRICA_NEO4J_BOLT_PORT` | `7688` |

### Lidas diretamente do ambiente do processo (não do `.env`)

| Variável | Default | Uso |
|---|---|---|
| `IFABRICA_APPROVAL_TOKEN` | — | Alternativa a `--token` em `approve`/`reject`. |
| `IFABRICA_BYPASS` | — | `1`/`true`/`yes` libera o gate com auditoria. |
| `IFABRICA_MCP_TRANSPORT` | `stdio` | Transporte do servidor MCP (`stdio` \| `http`). |

### Auxiliares e de teste

| Variável | Default | Uso |
|---|---|---|
| `FASTEMBED_CACHE_PATH` | — | Cache nativo do FastEmbed; usado quando `IFABRICA_EMBEDDING_CACHE_DIR` não é definido. |
| `IFABRICA_TEST_DATABASE_URL` | `postgresql://ifabrica:ifabrica@localhost:5433/ifabrica` | **Somente testes de integração.** A suíte apaga e recarrega os dados desse banco (`seed --reset`) — nunca aponte para um banco com dados reais. |

## 9. Receitas completas

### A. Ambiente local padrão

```bash
cp .env.example .env
docker compose up -d                    # Postgres (5433) + Neo4j (7688/7475)
docker compose ps                       # aguarde "healthy"
uv sync --extra dev
uv run ifabrica db migrate
uv run ifabrica db seed examples/ecommerce-demo/rules
uv run ifabrica consultar_regras --query "reembolso"
```

### B. Mínimo para Fase 1 (somente Postgres, embeddings desligados)

```dotenv
# .env
IFABRICA_DATABASE_URL=postgresql://ifabrica:ifabrica@localhost:5433/ifabrica
IFABRICA_EMBEDDING_PROVIDER=disabled
```

```bash
docker compose up -d postgres
uv run ifabrica db migrate
uv run ifabrica db seed examples/ecommerce-demo/rules
```

### C. Portas e credenciais customizadas

```dotenv
# .env
IFABRICA_PG_USER=minha_empresa
IFABRICA_PG_PASSWORD=troque-esta-senha
IFABRICA_PG_DB=regras
IFABRICA_PG_PORT=15433

IFABRICA_DATABASE_URL=postgresql://minha_empresa:troque-esta-senha@localhost:15433/regras

IFABRICA_NEO4J_AUTH=neo4j/uma-senha-forte-123
IFABRICA_NEO4J_BOLT_PORT=17688
IFABRICA_NEO4J_HTTP_PORT=17475
IFABRICA_NEO4J_URL=bolt://localhost:17688
IFABRICA_NEO4J_USER=neo4j
IFABRICA_NEO4J_PASSWORD=uma-senha-forte-123

IFABRICA_EMBEDDING_PROVIDER=auto
IFABRICA_EMBEDDING_CACHE_DIR=/caminho/persistente/ifabrica-models
```

```bash
docker compose down -v && docker compose up -d
docker compose ps
uv run ifabrica db migrate && uv run ifabrica db seed examples/ecommerce-demo/rules
```

### D. Postgres gerenciado + embeddings via API

```dotenv
# .env
IFABRICA_DATABASE_URL=postgresql://usuario:senha_codificada@db.exemplo.com:5432/ifabrica?sslmode=require
IFABRICA_DB_CONNECT_TIMEOUT=5

IFABRICA_EMBEDDING_PROVIDER=api
IFABRICA_EMBEDDING_API_BASE_URL=https://api.openai.com/v1
IFABRICA_EMBEDDING_API_KEY=sk-...
IFABRICA_EMBEDDING_API_MODEL=text-embedding-3-small
IFABRICA_EMBEDDING_API_DIM=768
IFABRICA_EMBEDDING_TIMEOUT=30
```

Nesse cenário não é necessário subir o Compose; rode `uv run ifabrica db migrate` (com pgvector habilitado) e `db seed`. Se não usar `impacto_regra`, o Neo4j pode ficar sem configuração.

### E. Servidor MCP somente leitura para agentes

Crie o role `ifabrica_ro` (seção 3.3) e use no cliente MCP:

```json
{
  "mcpServers": {
    "ifabrica-business-rules": {
      "command": "uvx",
      "args": ["--from", "/caminho/do/ifabrica-business-rules", "ifabrica-business-rules-mcp"],
      "env": {
        "IFABRICA_DATABASE_URL": "postgresql://ifabrica:ifabrica@localhost:5433/ifabrica",
        "IFABRICA_READONLY_DATABASE_URL": "postgresql://ifabrica_ro:troque-esta-senha@localhost:5433/ifabrica",
        "IFABRICA_MCP_READONLY": "true",
        "IFABRICA_EMBEDDING_PROVIDER": "disabled"
      }
    }
  }
}
```

### F. Gate em repositório-alvo (hooks)

```bash
# na raiz do repositório do ifabrica
uv run ifabrica install-hooks --project /caminho/do/repositorio-alvo
```

```dotenv
# /caminho/do/repositorio-alvo/.env  (adicione .env ao .gitignore)
IFABRICA_DATABASE_URL=postgresql://ifabrica:ifabrica@localhost:5433/ifabrica
IFABRICA_EMBEDDING_PROVIDER=disabled
```

## 10. Diagnóstico rápido

| Sintoma / erro | Causa provável | Solução |
|---|---|---|
| Gate bloqueia com `DB_UNAVAILABLE` mesmo com `docker compose up` | `.env` ausente/fora do CWD, URL com porta antiga, container ainda iniciando ou credenciais divergentes | `docker compose ps` (healthy), `uv run ifabrica db migrate --json` para testar a conexão, confira `IFABRICA_DATABASE_URL` e se `.env` está na raiz certa. |
| `password authentication failed` após trocar credenciais | Volume `pgdata` antigo manteve usuário/senha originais, ou URL não foi atualizada | Atualize `IFABRICA_DATABASE_URL` e recrie o volume em dev (`docker compose down -v && docker compose up -d`), depois `db migrate`/`db seed`. |
| `database "..." does not exist` | `IFABRICA_PG_DB` mudou depois da criação do volume | Mesma solução acima. |
| `port is already allocated` / `address already in use` | Outra instância do Compose ou um Postgres/Neo4j local usa a porta | `docker compose down` em outra cópia, `lsof -i :<porta>`, ou mude `IFABRICA_PG_PORT`/`IFABRICA_NEO4J_*_PORT` **e** as URLs. |
| `extension "vector" is not available` | Imagem sem pgvector ou banco gerenciado sem a extensão | Use `pgvector/pgvector:pg16` ou habilite `vector` no banco gerenciado com um usuário privilegiado. |
| `Container name "/ifabrica-postgres" is already in use` | Outro checkout do mesmo Compose está rodando | `docker compose down` na outra cópia ou ajuste nomes/portas localmente. |
| `GRAPH_UNAVAILABLE` em `impacto` | Neo4j parado, credenciais divergentes de `IFABRICA_NEO4J_AUTH` ou URL na porta errada | `docker compose ps neo4j`, use `bolt://localhost:7688` (porta do host), alinhe `IFABRICA_NEO4J_PASSWORD` com `IFABRICA_NEO4J_AUTH`. |
| `EMBEDDING_UNAVAILABLE` ou `embedding_unavailable: true` inesperado | Modelo não baixado/cache limpo, sem rede, dimensão divergente, chave de API ausente/inválida | Verifique `IFABRICA_EMBEDDING_PROVIDER`, `IFABRICA_EMBEDDING_DIM`, chave/base URL e cache persistente. A operação continua em modo lexical. |
| Busca não melhora mesmo com `auto` | `IFABRICA_EMBEDDING_PROVIDER=disabled` no `env` do cliente ou regras sem embedding no banco (`seed --no-embed`) | Habilite o provider e regenere com `db seed --reset` (dev) ou reindexe os vetores. |
| `MCP_UNAVAILABLE` / timeout | `IFABRICA_MCP_COMMAND` inválido, `uvx` fora do `PATH` de apps gráficos, timeout curto | Teste `ifabrica-business-rules-mcp` manualmente, use caminho absoluto, aumente `IFABRICA_MCP_CLIENT_TIMEOUT` ou simplifique o comando. |
| `IFABRICA_BYPASS=1` no `.env` não funciona | `IFABRICA_BYPASS` é lida do ambiente do processo, não do `.env` | Use `IFABRICA_BYPASS=1 git commit ...` (ou exporte no shell). |
| Hook falha com `No module named ifabrica` ou `not found` | O `ifabrica` gravado no hook aponta para venv movido/removido | Reinstale `ifabrica install-hooks --project <repo>` a partir do ambiente atual ou defina `IFABRICA_MCP_COMMAND`. |
| `APPROVAL_TOKEN_INVALID` | Token expirado, já usado ou aprovador diferente | Emita novo token com `ifabrica token issue --approver <nome>` e use logo em seguida. |
| `type`/validação de Settings falha ao carregar | Variável opcional deixada vazia (ex.: `IFABRICA_EMBEDDING_API_DIM=`) | Deixe variáveis opcionais **comentadas** em vez de atribuir vazio. |

## 11. Segurança e boas práticas

- `.env` está no `.gitignore`; nunca versione senhas, chaves de API ou tokens. Em repositórios-alvo de hooks, adicione `.env` ao `.gitignore` local.
- Troque as credenciais padrão (`ifabrica`/`ifabrica`, `neo4j`/`ifabrica-dev`) fora de ambientes locais descartáveis.
- Para agentes, prefira `IFABRICA_MCP_READONLY=true` + role PostgreSQL somente leitura (`IFABRICA_READONLY_DATABASE_URL`). O token de aprovação nunca deve estar no `env` do servidor MCP nem no prompt/contexto do modelo.
- `IFABRICA_APPROVAL_TOKEN` e `IFABRICA_BYPASS` são para uso pontual no ambiente do comando; evite colocá-los em `.env`, scripts compartilhados ou configuração persistente de clientes.
- O Compose publica portas em `0.0.0.0`; em máquinas compartilhadas restrinja o bind ao loopback ou use firewall.
- `IFABRICA_TEST_DATABASE_URL` aponta para o banco usado pelos testes de integração, que **truncam e recarregam dados** — nunca aponte para produção/homologação.
- `docker compose down -v` e `ifabrica db seed --reset` apagam dados (incluindo propostas, tokens, manifestos e auditoria); use apenas quando souber que o ambiente é descartável.
