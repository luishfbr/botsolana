# Runbook — Painel web

Painel só leitura do RF6, mais a aba Operação (ADR 0008). Roda no container `dashboard` e lê o banco com o papel `botsolana_dashboard`, que só tem `SELECT`.

## Acesso

| Onde | Endereço |
| --- | --- |
| No próprio computador | <http://127.0.0.1:8090> |
| De outra máquina | túnel SSH, depois <http://127.0.0.1:8090> |

A porta do host é 8090; dentro do container o painel escuta na 8080 (`docker-compose.yml`). Ela só é publicada em `127.0.0.1` e nunca fica exposta na rede. De outra máquina:

```bash
ssh -N -L 8090:127.0.0.1:8090 usuario@vps
```

Use `http://127.0.0.1:8090`, não `localhost` nem o IP da máquina: o cookie de sessão é `Secure`, e os navegadores só aceitam esse cookie sem HTTPS em `127.0.0.1` e `localhost`. **Safari:** se o login voltar sempre para a tela de senha, use Chrome ou Firefox.

## Senha

```bash
uv run python scripts/set_dashboard_password.py   # cria ou troca (mínimo de 16 caracteres)
docker compose up -d --force-recreate dashboard    # aplica a senha nova
```

O sistema guarda só o hash Argon2, em `secrets/dashboard_password_hash`. Esqueceu a senha? Rode o script de novo.

- **Tentativas:** 5 senhas erradas em 15 minutos bloqueiam o login por 15 minutos, inclusive para a senha certa. O bloqueio vale para todos os acessos, porque atrás do túnel todos chegam do mesmo endereço. Reiniciar o container zera o bloqueio.
- **Sessão:** expira após 30 minutos sem uso, ou 12 horas depois do login. Reiniciar o painel desloga.
- **Parâmetros:** todos ficam na seção `dashboard` do `config/config.yaml`.

## O que cada indicador significa

**Operação** (atualiza sozinha a cada 30 s)

- **Serviços:** "Rodando" se o último batimento tem menos de 90 s. O `collector`, o `screener` e o `paper` gravam um batimento a cada 30 s em `service_heartbeats` (ADR 0012 e 0024).
- **Janela de coleta:** dentro da janela, o coletor detecta tokens novos e busca dados on-chain. Fora dela, só atualiza o mercado dos tokens já detectados (ADR 0006).
- **Gate da Fase 0** (histórico: cumprido em 22/10, tag v0.1.0): horas seguidas com o coletor de pé, desde o último início do processo (ADR 0014). A meta é `dashboard.gate_continuous_hours` (4h; ADR 0019).
  - Zera quando o coletor reinicia. Com o batimento parado, a contagem fica em zero e o motivo aparece embaixo da barra.
  - Lacunas de provedor (ex.: Helius sobrecarregada) e pausas planejadas **não** zeram. Confira a lista de lacunas antes de fechar o gate.
  - Durante o gate, suba serviços novos com `docker compose up -d --no-deps <serviço>`, para não recriar o coletor.
  - O PC em repouso também zera (ADR 0015): o coletor grava uma lacuna "PC suspenso" ao acordar. Para evitar o repouso:
    - **macOS:** deixe na tomada e rode `caffeinate -dims` num terminal aberto, ou ative em Ajustes do Sistema → Bateria → Opções "Evitar repouso automático … quando conectado à energia".
    - **Windows:** Configurações → Sistema → Energia → "Quando conectado, colocar o dispositivo em suspensão após: Nunca" (ou `powercfg /change standby-timeout-ac 0`).
    - **Linux:** `systemd-inhibit --what=sleep --why=botsolana sleep infinity` num terminal aberto.
- **Créditos da Helius:** contados pelo próprio coletor (`provider_usage`), somados desde o início do **ciclo de cobrança** ("Ciclo desde…", `providers.helius.billing_cycle_day`; ADR 0018). Confira também o painel da Helius.
- **Lacunas:** as 30 mais recentes. As abertas aparecem destacadas.

**Screener** (RF2; ADR 0010, 0012 e 0013)

- **Tokens avaliados:** quantos tokens o screener avaliou ao menos uma vez. O gate da Fase 1 pede pelo menos 200 (`dashboard.screener_gate_min_tokens`).
- **Aprovados ao menos uma vez:** o screener reavalia cada snapshot nas primeiras 2h, então um token pode ser aprovado num momento e reprovado depois. A coluna "Agora" mostra a última avaliação.
- **Critérios na tabela:** ✓ passou, ✗ reprovou, ? sem dado (que também reprova), — o critério ainda não existia naquela avaliação. Passe o mouse para ver o valor medido e o limite.
- **Versão em uso:** versão das regras mais um hash dos limites. Mudou um limite no `config.yaml`, a versão muda.
- **Só a versão em uso conta:** a contagem de tokens, os aprovados, os motivos e a amostra usam só as avaliações da versão atual. Tokens avaliados só por versões anteriores aparecem numa nota, mas não contam para o gate. O histórico completo de cada token continua na página dele.
- **Score do RugCheck:** quanto **maior**, mais risco.

Revisão manual de uma amostra (foi assim que o gate da Fase 1 foi cumprido; ver `docs/revisoes/fase-1-screener.md`):

1. Clique em **Amostra para revisão (CSV)**. O link usa a semente 1; o mesmo link sempre sorteia os mesmos 20 aprovados e 20 nunca aprovados. Para outra amostra, use `/screener/sample.csv?seed=2`.
2. Abra cada token pelos links (DexScreener e RugCheck) e preencha `veredito` (`acertou` ou `errou`) e `comentario`.
3. Registre o resultado num arquivo novo em `docs/revisoes/`, no formato de `fase-1-screener-amostra-2.md`.

**Carteira de teste:** transações da carteira em `collector.test_wallet.address`, importadas pelo coletor a cada 5 minutos. Os valores em R$ usam a cotação do momento da importação.

**P&L** (Simulado ou Real)

- **Resultado:** vendas − compras − custos, em SOL e em R$. Cada linha usa a cotação do seu momento.
- **Taxa de acerto:** trades com resultado acima de zero. **Expectativa:** média por trade, já com custos.
- **Drawdown máximo:** maior queda do saldo da banca (R$) a partir de um pico anterior.
- **Gate da Fase 2:** ≥ 50 operações, expectativa > 0 e drawdown ≤ 30% (`dashboard.paper_gate_*`).
- **CSV:** todas as operações do modo escolhido, com horários em UTC e ponto como separador decimal. Textos que começam com `=`, `+`, `-` ou `@` ganham um apóstrofo na frente, para a planilha não executá-los como fórmula.

## Problemas comuns

| Sintoma | Causa provável |
| --- | --- |
| Container `dashboard` reiniciando | `docker compose logs dashboard`: `missing_secret` (rode o script de senha) ou `invalid_password_hash` (arquivo corrompido: rode o script de novo) |
| "Token CSRF inválido" | Página aberta há muito tempo ou painel reiniciado: recarregue |
| "Muitas tentativas" | Espere o horário indicado ou reinicie o container |
| Porta 8090 ocupada | Troque o lado do host em `ports` no `docker-compose.yml` (o lado do container continua 8080) |

## Limitação conhecida

A rede `frontend`, que publica a porta, desliga o masquerade para impedir que o container saia para a internet. Isso funciona num Docker Linux, mas o **Docker Desktop (Mac/Windows) ignora a opção**. O painel não faz chamadas externas, então isso não abre nenhuma porta de entrada. Num Docker Linux (servidor ou VPS), confirme que o bloqueio está ativo:

```bash
docker compose exec dashboard python -c "import socket; socket.create_connection(('1.1.1.1', 443), 5)"
# esperado num Docker Linux: erro de conexão
```
