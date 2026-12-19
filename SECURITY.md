# Política de Segurança

## Versões suportadas

| Versão | Suporte |
|---|---|
| 0.1.x (Fase 0–1) | Sim (alpha) |

## Reportando uma vulnerabilidade

Não abra uma issue pública para vulnerabilidades. Envie um e-mail para
`security@ifabrica.dev` com:

- descrição da vulnerabilidade e impacto;
- passos de reprodução (POC, se possível);
- versão/commit afetado;
- sugestão de correção, se houver.

Você receberá uma confirmação em até 72 horas. Trabalhamos de forma coordenada
para publicar uma correção e creditar o reporter (se desejado).

## Modelo de segurança (resumo)

- O gate é **fail-closed**: indisponibilidade do banco bloqueia o commit.
- Aprovações exigem token emitido fora do canal do modelo (`ifabrica token issue`),
  de uso único, com validade curta e hash armazenado (nunca o token em claro).
- Toda chamada de escrita e todo manifesto de validação são auditados em `rule_audit_log`.
- `IFABRICA_BYPASS=1` é permitido explicitamente pelo operador e registrado como
  `GATE_BYPASS_ATTEMPT`.
- Segredos nunca devem ser commitados; use variáveis de ambiente ou `.env` (ignorado pelo git).
