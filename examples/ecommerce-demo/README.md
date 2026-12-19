# E-commerce Demo (fictício) — projeto-exemplo

Loja fictícia **Loja Aurora** usada para validar o `ifabrica-business-rules` sem depender de código proprietário.

- `rules/` — 15 regras de negócio versionadas (YAML) carregadas por `ifabrica db seed examples/ecommerce-demo/rules`.
- `src/` — código Python fictício (checkout, reembolsos, frete, pagamentos, pedidos) usado para testar o gate em commits reais.
- `rule.yaml` — exemplo de arquivo para `ifabrica propose`.

## Regras incluídas

| Domínio | Regras |
|---|---|
| financeiro | `FIN-REFUND-001` (3 versões), `FIN-REFUND-002` |
| frete | `SHIP-FREE-001`, `SHIP-SLA-001` |
| desconto | `DISC-MAX-001` (2 versões), `DISC-STACK-001` |
| cancelamento | `CANCEL-001`, `CANCEL-002` |
| devolução | `RETURN-001` (2 versões), `RETURN-002` |
| pagamento | `PAY-PIX-001`, `PAY-CARD-001` |
| privacidade | `LGPD-001` |
| estoque | `STOCK-001` |
| pedidos | `ORDER-001` |

## Testando o gate neste projeto

```bash
# a partir da raiz do ifabrica-business-rules
uv run ifabrica db seed examples/ecommerce-demo/rules

cp -r examples/ecommerce-demo /tmp/ifabrica-demo && cd /tmp/ifabrica-demo
git init -q -b main && git add -A
git -c user.name=dev -c user.email=dev@example.com commit -qm "chore: versão inicial"

# instale os hooks (use o caminho do seu checkout)
uv --project /caminho/para/ifabrica-business-rules run ifabrica install-hooks --project .

# 1) alteração que viola FIN-REFUND-001 v3 → BLOCK (exit 1)
printf '\n# reembolso automatico de R$ 800 sem aprovacao de gerente\n' >> src/refunds.py
git add src/refunds.py
git -c user.name=dev -c user.email=dev@example.com commit -m "feat: reembolso automatico de R$ 800 sem aprovacao"

# 2) alteração compatível → PASS (exit 0)
git reset -q
printf '\n# reembolso acima de R$ 500 com aprovacao de gerente\n' >> src/refunds.py
git add src/refunds.py
git -c user.name=dev -c user.email=dev@example.com commit -m "feat: reembolso acima de R$ 500 com aprovacao de gerente"

# 3) bypass explícito e auditado → exit 0
printf '\n# reembolso automatico de R$ 900 sem aprovacao\n' >> src/refunds.py
git add src/refunds.py
IFABRICA_BYPASS=1 git -c user.name=dev -c user.email=dev@example.com commit -m "feat: reembolso automatico de R$ 900 sem aprovacao"
```

### Propondo uma alteração de regra

```bash
uv run ifabrica propose FIN-REFUND-001 --from-file examples/ecommerce-demo/rule.yaml \
  --justification "Elevar o limite para R$ 750 conforme decisão da diretoria"
# copie o proposal_id retornado
uv run ifabrica token issue --approver alice
uv run ifabrica approve <PROPOSAL_ID> --approver alice --token <TOKEN>
uv run ifabrica historico FIN-REFUND-001
```
