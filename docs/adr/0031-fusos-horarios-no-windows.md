# ADR 0031 — Base de fusos horários no Windows (`tzdata`)

- **Status:** aceito
- **Data:** 2026-11-25
- **Decisores:** Luis Henrique

## Contexto

`core/clock.py` carrega `ZoneInfo("America/Sao_Paulo")` na importação, e `core/config.py` valida o fuso de `daily_reset_timezone` do mesmo jeito. O `zoneinfo` da biblioteca padrão usa a base IANA do sistema operacional. Linux e macOS têm essa base; o Windows não.

Em 25/11, numa máquina Windows sem WSL, 44 arquivos de teste falharam na coleta com `ZoneInfoNotFoundError: 'No time zone found with key America/Sao_Paulo'`. O laboratório (`python -m botsolana.lab`) também não sobe. O projeto vai ser usado por outra pessoa, em outro PC, e não dá para supor Linux ou WSL.

## Opções

| Opção | Prós | Contras |
| --- | --- | --- |
| **`tzdata` só no Windows (escolhida)** | Pacote mantido pelos core devs do Python e indicado na documentação do `zoneinfo`; puro Python, sem código nativo; containers e CI no Linux não mudam | Mais uma dependência no `uv.lock` |
| `tzdata` em todos os sistemas | O container deixa de depender do tzdata do Debian | Muda a imagem sem necessidade |
| Exigir WSL 2 no Windows | Nenhuma dependência nova | Quem usa Windows nativo continua sem rodar testes nem o laboratório |

## Decisão

1. Dependência `tzdata` com marcador `sys_platform == 'win32'` no `pyproject.toml`.
2. Os testes que leem arquivos do repositório passam a usar `encoding="utf-8"`: no Windows, o padrão é cp1252 e quebra com os acentos do `config/lab.yaml`. O código de produção já fazia isso.

## Consequências

- `uv sync` no Windows instala o `tzdata`. No Linux (CI, containers) ele não entra.
- O Dependabot passa a propor atualizações do `tzdata`, como faz com as outras dependências.
