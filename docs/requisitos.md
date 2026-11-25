# Bot de Meme Coins Solana — Requisitos

Oct 10, 2026 · @Luis Henrique

> Cópia versionada do documento do projeto "Bot Solana" no claude.ai. Mudanças de requisito são feitas lá e replicadas aqui no mesmo PR que as implementa.

> **Status (25/11/2026): projeto encerrado como estudo** ([ADR 0032](adr/0032-encerramento-do-projeto.md)). As Fases 0 e 1 cumpriram o gate. A Fase 2 foi encerrada em 02/11/2026 sem cumprir o gate: nenhuma estratégia teve expectativa positiva depois dos custos. A Fase 3 não acontece. O texto abaixo é o requisito original, mantido como referência.

## Visão geral e objetivos

O projeto é um sistema em Python que coleta dados de meme coins na Solana, filtra tokens com o checklist anti-golpe, opera primeiro em simulação e só depois com R$ 200 reais. O objetivo principal é aprender e medir com honestidade se a estratégia tem expectativa positiva após custos.

**Objetivos**

1. Construir uma base histórica própria de tokens novos, incluindo os que morreram.
2. Automatizar o checklist de segurança (screener) e os alertas.
3. Simular operações com cotações e custos reais (paper trading).
4. Operar 15 dias com dinheiro real, dentro de limites rígidos de risco.
5. Manter controle fiscal desde o primeiro dia.

**Escopo**

- Somente a rede Solana.
- Somente operações à vista (spot) via agregador de DEX.
- Um único operador (o autor), uma única carteira do bot.

**Fora de escopo**

- Alavancagem, derivativos, empréstimos ou staking.
- Outras redes (Ethereum, Base, BNB).
- Copiar carteiras automaticamente sem passar pelo screener.
- Gestão de dinheiro de terceiros.

**Critério de sucesso do paper trading (gate para dinheiro real)**

| Métrica | Meta |
| --- | --- |
| Número de operações simuladas | ≥ 50 |
| Expectativa por trade, após todos os custos | > 0 |
| Drawdown máximo da banca simulada | ≤ 30% |
| Divergência entre preço simulado e cotação real | registrada em 100% dos trades |
| Dias sem falha do coletor | ≥ 90% dos dias de janela de coleta (ADR 0006) |

Se qualquer meta não for atingida, o paper trading continua ou a estratégia é revista. O calendário não aprova a fase seguinte; os números aprovam.

## Fases e cronograma

São quatro fases em sequência, cada uma com um gate que precisa ser cumprido antes da próxima. As durações são estimativas; os gates mandam.

1. **Fase 0 — Fundação (semana 1).** Estrutura do projeto, Docker, banco de dados, coletor (RF1) e painel básico de P&L/IR (RF6).
   - Gate: coletor rodando 4h seguidas (ADR 0019) com lacunas registradas e painel lendo transações de uma carteira de teste.
2. **Fase 1 — Screener (semana 2).** RF2 sobre os dados coletados. O RF5 (alertas) foi adiado para a Fase 3 (ADR 0017 e ADR 0021).
   - Gate: screener avaliou ≥ 200 tokens e o autor revisou manualmente uma amostra de aprovados e reprovados.
3. **Fase 2 — Paper trading (≥ 20 dias de janela de coleta; ver ADR 0006).** RF3 com banca fictícia de R$ 200 e as regras completas.
   - Gate: critério de sucesso da seção Visão geral (≥ 50 operações, expectativa > 0 após custos, drawdown ≤ 30%).
4. **Fase 3 — Operação real (15 dias).** RF4 com R$ 200 reais, na VPS, em carteira exclusiva.
   - Encerramento: relatório comparando simulado × real e decisão de continuar, ajustar ou parar.

Se o gate da Fase 2 não for atingido em 20 dias de janela de coleta, a estratégia é revisada e o paper trading recomeça; a Fase 3 não começa por prazo vencido.

## Regras de negócio

A banca é de R$ 200, com R$ 20 de reserva intocável em SOL e R$ 10 por operação. As mesmas regras valem na simulação e na operação real, para que os resultados sejam comparáveis.

**Banca e limites**

| Parâmetro | Valor | Observação |
| --- | --- | --- |
| Banca total | R$ 200 | Fechada: nunca é reposta |
| Reserva para taxas (SOL) | R$ 20 | Nunca usada em trade |
| Capital de trade | R$ 180 | Gira entre operações |
| Valor por operação | R$ 10 | ~5% da banca; revisável após o paper trading |
| Posições abertas simultâneas | máx. 4 | Exposição máx. de R$ 40 |
| Operações por dia | até 5 | Teto, nunca meta |
| Perda máxima diária | R$ 20 | Bot pausa até 00:00 do dia seguinte |
| Stop da banca | capital < R$ 100 | Bot desliga; revisão manual obrigatória |

Todos os parâmetros ficam num arquivo de configuração, nunca espalhados no código. Valores em reais são convertidos para SOL pela cotação do momento.

**Regras de entrada**

1. O token passou em todos os critérios eliminatórios do screener (ver Requisitos funcionais) e no sinal de entrada configurado (ADR 0021).
2. Há capital livre, posições abertas < 4 e trades do dia < 5.
3. O limite de perda diária não foi atingido.
4. A cotação do agregador mostra impacto de preço abaixo do limite configurado (sugestão inicial: 2%).
5. Não há posição aberta no mesmo token (sem preço médio para baixo).

**Regras de saída (a primeira que ocorrer)**

1. **Corte de perda:** preço efetivo de venda −40% em relação à entrada.
2. **Realização parcial:** ao atingir 2x, vende 50% da posição; o restante segue com corte de perda no preço de entrada.
3. **Saída por tempo:** sem atingir 2x em 6 horas, vende tudo.
4. **Saída de emergência:** queda de liquidez do pool acima de 50% em 5 minutos, ou mint/freeze authority reativada.
5. **Kill switch:** comando manual que vende todas as posições e desliga o bot.

Os percentuais de corte, alvo e tempo são hipóteses iniciais. O paper trading serve justamente para calibrá-los com dados.

## Requisitos funcionais

O sistema tem seis módulos, construídos nesta ordem; cada um é útil sozinho antes do próximo existir.

**RF1 — Coletor de dados**

- RF1.1 Detectar tokens novos na Solana em tempo real (websocket ou API de indexador). "Tokens novos" são os que migram do pump.fun para um pool de DEX, acompanhados desde a migração (ADR 0004).
- RF1.2 Para cada token, gravar snapshots periódicos: preço, liquidez do pool, market cap, volume, número de holders e top holders.
- RF1.3 Frequência de snapshot maior nas primeiras horas de vida do token e menor depois (1 min nas primeiras 2h, 15 min até 48h, 1h até 7 dias e 1 checagem por dia até a morte do token).
- RF1.4 Manter o histórico de tokens que morreram (liquidez zerada); nada é apagado.
- RF1.5 Registrar falhas e lacunas de coleta, com horário de início e fim. Pausas planejadas fora da janela de coleta são registradas com o motivo `planned_pause` e não contam como falha.
- RF1.6 Coletar em janelas: um bloco contínuo de dias por mês concentra a detecção de tokens novos e os dados on-chain (holders, top holders e autoridades). Fora da janela, só continuam os snapshots de mercado dos tokens já detectados. A detecção para 48h antes do fim da janela, e o paper trading não abre posições nas últimas 6h (ADR 0006).

**RF2 — Screener (checklist automatizado)**

Critérios eliminatórios, todos obrigatórios:

- RF2.1 Mint authority revogada.
- RF2.2 Freeze authority revogada.
- RF2.3 Liquidez do pool acima do mínimo configurado.
- RF2.4 Concentração dos 10 maiores holders abaixo do limite, **excluindo** pool de liquidez, corretoras e endereços de queima.
- RF2.5 Participação da carteira do criador abaixo do limite.
- RF2.6 Sem indício de bundle ou rede de insiders: carteiras coordenadas não podem concentrar o supply (detecção de insiders do RugCheck; ADR 0010).
- RF2.8 Sem extensões Token-2022 fora da lista permitida (hoje só as de metadados): extensões como delegado permanente, hook ou taxa de transferência e conta congelada por padrão permitem tomar ou travar os tokens dos holders (ADR 0013).
- RF2.9 Dados de mercado recentes: o snapshot usado na avaliação não pode passar da idade máxima configurada na hora da decisão (ADR 0020).

Critérios de pontuação (ranking entre os aprovados): idade do token, crescimento de holders, volume em relação à liquidez, relatório de ferramenta externa (ex.: RugCheck).

- RF2.7 Gravar o resultado de cada critério por token, aprovado ou não, para análise posterior dos falsos positivos e negativos.

**RF3 — Motor de simulação (paper trading)**

- RF3.1 Aplicar as mesmas regras de entrada e saída da operação real.
- RF3.2 Na entrada e na saída, obter cotação real do agregador (Jupiter) sem executar, registrando preço efetivo, impacto de preço e rota.
- RF3.3 Somar custos estimados: taxa de rede, taxa de prioridade, taxa do agregador/pool, aluguel da conta do token (e sua devolução) e uma penalidade configurável de slippage/MEV.
- RF3.4 Se a venda for impossível (liquidez zerada, honeypot), registrar a posição como perda total.
- RF3.5 Manter uma banca fictícia de R$ 200 com todos os limites da seção de Regras de negócio.

**RF4 — Execução real**

- RF4.1 Só pode ser ativada manualmente, após o gate do paper trading.
- RF4.2 Executar swaps via agregador, com tolerância de slippage configurável e baixa.
- RF4.3 Fechar a conta do token após a venda total, recuperando o aluguel.
- RF4.4 Confirmar cada transação na blockchain e reconciliar o saldo real com o saldo esperado; divergência pausa o bot.
- RF4.5 Limites de banca codificados de forma que nenhuma configuração os ultrapasse.
- RF4.6 Kill switch acessível pelo painel e pelo Telegram.

**RF5 — Alertas (Telegram)** — adiado para a Fase 3 (ADR 0017 e ADR 0021).

- RF5.1 Token aprovado no screener.
- RF5.2 Entrada e saída de posição, com motivo da saída.
- RF5.3 Queda brusca de liquidez em token com posição aberta.
- RF5.4 Limite diário atingido, stop da banca e falhas do coletor.
- RF5.5 Resumo diário: trades, resultado, custos e saldo.

**RF6 — Painel web (P&L e IR)**

- RF6.1 Posições abertas e histórico de trades, com preço efetivo e custos detalhados.
- RF6.2 Curva da banca, drawdown, taxa de acerto e expectativa por trade.
- RF6.3 Comparação simulado × real (quando houver as duas fases).
- RF6.4 Contador fiscal mensal (ver seção Fiscal).
- RF6.5 Diário de trades: motivo da entrada e o checklist que a aprovou.
- RF6.6 Exportação em CSV de todas as operações.

## Requisitos não funcionais

Tudo roda em Python, em containers Docker que se comunicam apenas pelo banco; só o motor de trading fala com a carteira.

Cada módulo é um container independente: se o screener cair, o coletor continua gravando.

**Stack**

- Python 3.12+, `asyncio` para coleta em tempo real.
- PostgreSQL para dados operacionais; DuckDB/pandas para análise e backtest.
- Painel web leve (ex.: FastAPI + HTMX, ou Streamlit) protegido por senha.
- Docker Compose orquestrando todos os containers.

**Hospedagem**

- Fases 0 a 2: PC local com Docker. Lacunas quando o PC desliga são registradas (RF1.5).
- Fase 3: VPS básica, mesmo `docker-compose.yml`, migração = copiar configuração e subir.

**Segurança**

- Nas Fases 0 a 2, nenhuma chave privada existe no sistema.
- Na Fase 3, a chave fica em arquivo de segredo fora do repositório, só no container do motor.
- Carteira do bot exclusiva, com saldo limitado à banca.
- Painel acessível só por senha forte, via VPN ou túnel; nenhuma porta do banco exposta.
- `.env` e segredos no `.gitignore` desde o primeiro commit.

**Confiabilidade e observabilidade**

- Logs estruturados (JSON) de cada decisão do screener e do motor, com motivo.
- Healthcheck por container; alerta no Telegram se algum parar.
- Retentativas com backoff em chamadas de API; respeito aos limites de requisição dos provedores.
- Backup diário do banco.

**Qualidade**

- Testes automatizados das regras de entrada, saída e limites de banca antes da Fase 3.
- Parâmetros (limites, percentuais, critérios) num único arquivo de configuração versionado.

## Modelo de dados

Oito tabelas cobrem o projeto; `trades` serve à simulação e à operação real, separadas pela coluna `modo`. Cada compra ou venda é uma linha em `trade_fills` (ver ADR 0003).

| Tabela | Uma linha por | Colunas principais |
| --- | --- | --- |
| `tokens` | token detectado | mint (contrato), nome, símbolo, criador, criado_em, pool, mint_authority, freeze_authority, morto_em |
| `token_snapshots` | token × momento | token, ts, preço_sol, liquidez_sol, market_cap_sol, volume, holders, top10_pct_ajustado, cotação SOL/BRL |
| `screener_results` | token × avaliação | token, ts, versão do screener, resultado de cada critério (JSONB), score, aprovado |
| `trades` | posição | id, modo (paper/real), token, status, aberta_em, fechada_em, motivo_final, checklist que aprovou a entrada |
| `trade_fills` | compra ou venda | posição, lado, motivo, qtd, sol, preço_cotado, preço_efetivo, impacto, rota, valor_brl, tx_hash |
| `trade_costs` | custo de uma operação | posição, execução, tipo (rede, prioridade, agregador, pool, aluguel, devolução, penalidade), valor_sol, valor_brl |
| `bankroll_events` | movimento da banca | ts, modo, tipo, variação e saldo antes/depois em SOL e BRL |
| `collector_gaps` | lacuna de coleta | componente, início, fim, motivo |

- Todo valor monetário é gravado em SOL e em BRL, com a cotação SOL/BRL usada.
- Horários em UTC no banco; o painel exibe em horário de Brasília.
- Sugestão de banco: PostgreSQL no container (DuckDB para análises e backtest a partir de exportações).

## Requisitos fiscais e regulatórios

Na escala prevista (~75 operações de R$ 10, cerca de R$ 750 em vendas), não há imposto nem DeCripto; ainda assim, o sistema controla tudo desde o primeiro dia, inclusive na simulação.

**Regras consideradas (pessoa física, outubro de 2026)**

- Cada troca token → SOL ou SOL → token é uma alienação para a Receita, mesmo sem voltar para reais.
- Vendas em exchange brasileira até R$ 35 mil no mês: ganho isento. Acima disso: ganho de capital de 15% a 22,5%, com DARF mensal.
- Operações via DEX/carteira própria acontecem fora da corretora brasileira; o reporte à Receita (DeCripto, via e-CAC) é responsabilidade do próprio investidor quando o volume mensal passa do limite.
- Declaração anual: criptoativos na ficha Bens e Direitos, grupo 08.
- A corretora brasileira usada para Pix e compra de SOL deve estar autorizada ou em processo de autorização no Banco Central.

**Requisitos**

- RFI1 Contador mensal do total vendido (em BRL), somando todas as alienações, com alerta em 50%, 80% e 100% do limite de R$ 35 mil.
- RFI2 Cálculo de ganho de capital por operação, pelo custo médio, em BRL.
- RFI3 Na simulação, o contador roda igual, para mostrar o que aconteceria com dinheiro real.
- RFI4 Relatório anual exportável: posição em 31/12, total vendido por mês e resultado.
- RFI5 Guardar hash de cada transação e comprovantes de depósito, saque e transferência entre corretora e carteira (origem dos recursos).

As regras fiscais mudam; antes de declarar ou se o volume crescer, confirmar com um contador.

## Riscos, premissas e questões em aberto

O maior risco é a simulação parecer melhor que a realidade; quase todas as mitigações abaixo existem para fechar essa diferença.

| Risco | Impacto | Mitigação |
| --- | --- | --- |
| Simulação otimista (custos, slippage, MEV subestimados) | Aprovar uma estratégia que perde dinheiro | Cotação real em toda entrada/saída; penalidade de slippage; comparação simulado × real |
| Viés de sobrevivência nos dados | Backtest irrealista | Coletor grava tokens desde o lançamento e nunca apaga os mortos |
| Rug pull ou honeypot não detectado | Perda total da posição | Screener eliminatório + tamanho de posição de 5% |
| Custos fixos altos em trades de R$ 10 | Expectativa negativa só por custo | Medir custo real por trade; aumentar valor e reduzir número de trades se necessário |
| Bug na execução real | Perda acima dos limites | Limites codificados, reconciliação de saldo, kill switch, carteira exclusiva |
| Vazamento da chave privada | Perda da carteira do bot | Chave só na VPS, fora do código e do Git; carteira com saldo mínimo |
| Queda do PC/VPS ou da API | Posição sem saída; lacuna de dados | Alertas de falha; registro de lacunas; saída de emergência ao voltar |
| Mudança de regime do mercado | Estratégia para de funcionar | Revisar métricas semanalmente; regras de parada da banca |
| Mudança de regra fiscal | Cálculo de IR incorreto | Parâmetros fiscais em configuração; validar com contador |

**Premissas**

- A banca de R$ 200 é dinheiro que o autor aceita perder integralmente.
- APIs públicas e planos gratuitos dos provedores de dados são suficientes na Fase 0 a 2.
- O PC local roda as Fases 0 a 2; a Fase 3 roda numa VPS básica com Docker.

**Questões em aberto**

- [x] Qual provedor de dados principal? → PumpPortal (detecção), DexScreener (mercado), Helius gratuito com orçamento (holders), Binance (SOL/BRL). Ver ADR 0004.
- [x] Qual corretora brasileira para Pix e compra de SOL? → Não se aplica: a Fase 3 não acontece (ADR 0032).
- [x] Os percentuais de corte (−40%), alvo (2x) e tempo (6h) são mantidos após o paper trading? → Nenhuma combinação de entrada e saída testada teve expectativa positiva (estudo do laboratório; ADR 0032).
- [x] O valor por trade de R$ 10 se paga diante dos custos fixos medidos na simulação? → Não foi medido no serviço `paper`. No laboratório, a ida e volta custou ~3,3% por trade (C6).
- [x] Qual VPS e região? → Não se aplica: a Fase 3 não acontece (ADR 0032).
