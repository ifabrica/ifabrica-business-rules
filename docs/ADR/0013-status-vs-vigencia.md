# ADR-0013 — Status versus vigência (`as_of`)

- **Status**: aceita
- **Data**: 2026-12-19

## Contexto

Cada versão de regra tem dois conceitos distintos:

- **Ciclo de vida (`status`)**: `proposed`, `active`, `superseded`, `rejected` (e `draft`/`approved` reservados no `CHECK`).
- **Vigência de negócio (`valid_from`, `valid_to`)**: janela semiaberta `[valid_from, valid_to)` em que a versão valia; `valid_to = NULL` significa "sem fim previsto".

O critério de aceite da Fase 1 exige que `consultar_regras --as-of <data>` devolva a versão correta para qualquer data do histórico. Exemplo real do projeto-exemplo (`FIN-REFUND-001`):

| Versão | Status atual | `valid_from` | `valid_to` |
|---|---|---|---|
| v1 | `superseded` | 2025-01-01 | 2026-03-01 |
| v2 | `superseded` | 2026-03-01 | 2026-10-01 |
| v3 | `active` | 2026-10-01 | `NULL` |

Consultar com `as_of = 2026-02-01` deve retornar v1; com `as_of = 2026-06-01`, v2; com `as_of = 2026-12-01`, v3. Se o filtro temporal usasse apenas `status = 'active'`, qualquer consulta histórica retornaria v3 — errado. Se ignorasse a janela e incluísse todas as `superseded`, consultas históricas retornariam versões fora do intervalo.

Há ainda um caso sutil: uma versão ativada por `aprovar_regra` tem `valid_from = instante da aprovação`; um `as_of` anterior a esse instante não deve vê-la, mesmo sendo a `active` atual. A janela já cobre isso.

## Decisão

O pré-filtro temporal obrigatório (`TemporalFilter.where`) usa:

```sql
rv.status IN ('active', 'superseded')
AND rv.valid_from <= :as_of
AND (rv.valid_to IS NULL OR :as_of < rv.valid_to)
[AND r.domain = :domain]
```

Regras complementares:

1. **Estados não históricos nunca são recuperados**: `draft`, `proposed`, `approved` e `rejected` ficam fora. `approved` não é usado na v1.
2. **`active` + `superseded` cobrem o histórico**: a versão corrente é `active`; as que já foram ativas são `superseded` e preservam sua janela encerrada. A janela `[valid_from, valid_to)` decide se cada uma estava vigente em `as_of`.
3. **`valid_to` é exclusivo**: a versão vale para `as_of >= valid_from` e `as_of < valid_to`. No instante exato de uma troca, vale a versão nova (`valid_from = T`), e a antiga (`valid_to = T`) já não vale. Isso evita sobreposição em fronteiras quando v1 termina em `T` e v2 começa em `T`.
4. **No máximo uma versão `active` por regra**: garantido pelo índice único parcial `uq_rule_versions_one_active ON rule_versions (rule_id) WHERE status = 'active'`.
5. **Transições em aprovação** (`aprovar_regra`), na mesma transação:
   - a versão `active` anterior recebe `status = 'superseded'` e `valid_to = now`;
   - a versão `proposed` da proposta recebe `status = 'active'`, `valid_from = now`, `valid_to = NULL`, `transaction_time = now`.
   - Como o índice único é verificado ao final do comando, a ordem (encerrar a anterior antes de ativar a nova) evita violação.
6. **Rejeição** (`rejeitar_regra`): a versão vai para `rejected`, não altera a versão ativa e nunca é recuperada. `proposed`/`rejected` mantêm `valid_from` de criação e `valid_to = NULL`, mas estão fora do filtro por status.
7. **Seed**: exatamente uma versão por regra tem `valid_to: null` e recebe `status = 'active'`; as demais recebem `superseded`. O carregador rejeita janelas sobrepostas (`prev.valid_to > cur.valid_from`) e `valid_to <= valid_from`.
8. **Filtros de histórico** (`historico_regra --from/--to`): selecionam versões cuja janela se sobrepõe ao intervalo consultado (`valid_to IS NULL OR valid_to > from`; `valid_from < to`), sem restringir status — o histórico mostra também propostas e rejeitadas.
9. **`as_of` default**: agora UTC. Datas sem fuso são interpretadas como UTC (`ensure_aware`).

## Alternativas consideradas

| Alternativa | Por que foi rejeitada |
|---|---|
| Filtrar apenas `status = 'active'` | Quebra o requisito de `as_of`: consultas passadas retornariam a versão atual em vez da histórica. |
| Filtrar apenas pela janela `[valid_from, valid_to)` sem `status` | Versões `proposed` e `rejected` têm `valid_to = NULL` e `valid_from <= now`; seriam recuperadas e poderiam bloquear commits sem aprovação humana. |
| Modelo com tabela de validade separada / intervalos por versão (SCD-2 puro) | Complexidade extra sem ganho: a própria linha da versão já guarda a janela e o status é suficiente para distinguir históricas de propostas. |
| Fechar a janela em `[valid_from, valid_to]` (inclusivo nos dois lados) | No instante de troca (`valid_to = T`, `valid_from = T`) duas versões casariam; o filtro semiaberto elimina a ambiguidade e é o padrão de intervalos temporais. |
| Coluna booleana `is_current` independente de `status` | Duplicaria estado sujeito a inconsistência; status + janela + índice parcial único já garantem a invariante. |
| Deletar/sobrescrever versões antigas | Perderia histórico, proveniência e a capacidade de auditoria por `as_of`. |

## Consequências

**Positivas**

- `consultar_regras` e `validar_alteracao` honram qualquer `as_of` do histórico sem caminho de código separado: é sempre o mesmo `WHERE`.
- A garantia "nunca retornar regra fora da vigência" é estrutural (pré-filtro antes do ranking), não depende do score nem do modelo.
- O histórico é integral: a versão anterior permanece com `content_hash`, `content`, `natural_language` e `valid_from`/`valid_to` originais.
- Versões propostas/rejeitadas não vazam para o gate antes da aprovação humana.

**Negativas / operacionais**

- Consultas de validação em produção (sem `as_of`) enxergam apenas a versão `active` com `valid_from <= now`; logo após aprovar, a nova versão passa a valer imediatamente e a anterior deixa de valer no mesmo instante (não há janela de transição). Isso é intencional: aprovação = vigência imediata. Se no futuro for necessário agendamento, pode-se adicionar um `valid_from` futuro na aprovação sem mudar o filtro.
- O `CHECK` de status inclui `draft` e `approved` reservados; qualquer uso futuro precisa definir transições e revisar este filtro.
- Dados seed com janelas sobrepostas ou mais de uma versão `valid_to: null` são rejeitados no carregamento (`INVALID_CONTENT`), exigindo correção do YAML.

## Referências

- Código: `src/ifabrica/retrieval/temporal_filter.py`, `src/ifabrica/storage/postgres.py` (`approve_proposal`, `reject_proposal`, `list_rule_versions`), `src/ifabrica/storage/seed.py`, `src/ifabrica/storage/migrations/001_init.sql`.
- Documentos: [DATA_MODEL.md](../DATA_MODEL.md), [ARCHITECTURE.md](../ARCHITECTURE.md), `docs/PLAN.md` §4.3 e §6.1.
- Testes: `tests/integration/test_retrieval.py` (`as_of` retorna v1/v2/v3), `tests/integration/test_proposals.py` (aprovação encerra anterior com `valid_to`), `tests/unit/test_temporal_and_search_helpers.py`.
