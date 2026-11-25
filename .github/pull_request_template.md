## O que muda

<!-- Resumo em 2–3 linhas. Para PR de fase: qual fase e quais requisitos (RFx) entraram. -->

## Tipo

- [ ] PR de fase (gate)
- [ ] Correção (`fix/*`)
- [ ] Dependências / infraestrutura

## Gate da fase (só para PR de fase)

<!-- Copie o gate de docs/requisitos.md e anexe a evidência de cada item (prints, consultas SQL, logs). -->

- [ ] ...

## Checklist (definição de pronto — CLAUDE.md §7)

- [ ] `ruff`, `mypy`, `bandit` e `pytest` passando (CI verde)
- [ ] Testes para o comportamento novo
- [ ] Nenhum segredo, chave ou porta exposta introduzida
- [ ] Parâmetros de negócio só em `config/config.yaml` (ou `config/lab.yaml`, no laboratório)
- [ ] Documentação atualizada (README, ADR ou runbook)
- [ ] Decisões novas registradas em `docs/adr/`
