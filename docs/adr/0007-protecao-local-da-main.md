# ADR 0007 — Proteção da `main` por hook local

- **Status:** aceito
- **Data:** 2026-10-20
- **Decisores:** Luis Henrique
- **Substitui em parte:** ADR 0001 (consequência "a `main` precisa de proteção de branch no GitHub")

## Contexto

O ADR 0001 previa proteção de branch no GitHub para a `main`: PR obrigatório e sem force push. O repositório é privado, numa conta Free, e o GitHub só oferece proteção de branch e rulesets em repositório privado a partir do plano Pro. A API respondeu `403 Upgrade to GitHub Pro`.

O que já existia: o hook `no-commit-to-branch` do pre-commit bloqueia commits locais na `main`. Ele não impede push direto, force push nem remoção da branch remota.

## Opções

| Opção | Custo | Protege contra |
| --- | --- | --- |
| **Hook local de pre-push (escolhida)** | Grátis | Push para a `main` e force push a partir desta máquina |
| GitHub Pro | US$ 4/mês | Tudo, em qualquer máquina, aplicado pelo servidor |
| Tornar o repositório público | Grátis | Tudo |
| Não fazer nada | Grátis | Só commits locais na `main` |

Tornar o repositório público foi descartado: exporia a estratégia e a configuração de risco.

## Decisão

Um hook `pre-push` próprio (`scripts/git_hooks/pre_push.py`, só com a biblioteca padrão), instalado por `scripts/install_git_hooks.py` junto com o pre-commit:

- recusa qualquer push com destino à `main`, inclusive criação e remoção, sem exceção configurável. A `main` só recebe código pelo merge de PR, feito no GitHub;
- recusa force push em qualquer branch. Fora da `main`, pode ser liberado conscientemente com `BOTSOLANA_ALLOW_FORCE_PUSH=1`;
- recusa o push quando o remoto tem commits que não existem localmente, pedindo `git fetch` antes.

O hook não usa o framework pre-commit porque ele pula os pushes que apagam branches.

## Consequências

- A proteção vale só nesta máquina e pode ser contornada com `--no-verify`. Ela evita acidentes, não má-fé. Com um único operador numa única máquina, esse é o risco real.
- Reavaliar o GitHub Pro antes da Fase 3, ou se o projeto passar a ter outra pessoa ou outra máquina.
- O setup de uma máquina nova passa a ser `uv run python scripts/install_git_hooks.py`.
