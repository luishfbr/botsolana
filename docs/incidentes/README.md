# Incidentes

Registro de incidentes de segurança e de operação, como pede o `SECURITY.md`. Cada incidente tem a data, o que aconteceu, o impacto, a correção e o que muda para não se repetir.

Nunca descreva aqui um segredo, mesmo vazado e já revogado: diga só qual segredo foi e quando foi trocado.

| Data | Incidente | Impacto | Correção |
| --- | --- | --- | --- |
| 31/10/2026 | [`--help` ligou o laboratório](#2026-10-31--help-ligou-o-laboratório) | 5 trades falsos no banco da rodada 5 | ADR 0028 |

## 2026-10-31 — `--help` ligou o laboratório

- **O que aconteceu:** às 10:06 (Brasília), o Claude rodou `python -m botsolana.lab --help`. O comando não tratava argumentos desconhecidos e ligou o bot por cerca de 1 minuto.
- **Impacto:** 5 trades do `padre_soon_0ms` foram gravados no banco da rodada 5 (`data/lab.sqlite_v4_rodada5`), entre 13:06 e 13:07 UTC, com 1 posição aberta. Nenhum dinheiro real envolvido e nenhum segredo exposto.
- **Correção:** o CLI passou a recusar argumentos desconhecidos (ADR 0028). Os 5 trades ficaram fora de todos os números do estudo (corte em `opened_at < 2026-10-31`), e qualquer análise nova desse banco precisa aplicar o mesmo corte.
- **Fonte:** `docs/analises/estudo-laboratorio.md`, rodada 5.
