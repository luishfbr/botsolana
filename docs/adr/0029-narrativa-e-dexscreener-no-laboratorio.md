# ADR 0029 — Narrativa e DexScreener no laboratório

- **Status:** aceito
- **Data:** 2026-10-31
- **Decisores:** Luis Henrique
- **Complementa:** ADR 0027 (termômetro e metadata) e ADR 0028 (cópias)

## Contexto

Na rodada 6, as duas estratégias "principal" bateram o stop do dia em 1 a 2 horas. O autor quer filtrar melhor a entrada e cruzar com as postagens, ou seja, com a narrativa do token.

O que já é gravado (ADR 0027) não basta:
- ter twitter não ajudou: −8,9% em 61 tokens;
- 44% dos tokens têm metadata fora do IPFS e ficam sem links;
- não sabemos para onde o link aponta, nem se existe uma onda de tokens parecidos.

## Opções consideradas

- **A. Tipo do link do twitter:** tweet, comunidade ou perfil. Grátis, sai do link que já gravamos.
- **B. Onda de narrativa:** tokens de nome igual ou parecido criados pouco antes. Grátis, vem da própria blockchain.
- **C. DexScreener:** se o dev pagou perfil ou boost. Grátis e sem chave, de um provedor que o projeto já usa (ADR 0004).
- **D. API do X:** posts, curtidas e seguidores. É paga e ficou de fora. Raspar o X sem a API viola os termos e quebra com frequência.

O autor escolheu A, B e C, **só como registro**. O filtro sai da análise, e é validado com dados novos.

## Decisões

### A — `twitter_tipo`
- Calculado do link já normalizado no metadata:
  - `tweet`: há `/status/` no caminho;
  - `comunidade`: `i/communities`;
  - `perfil`: um nome só;
  - `outro`: outro site, busca ou hashtag;
  - `nenhum`: sem link.

### B — onda de narrativa
- O ledger guarda os tokens criados (cotados em SOL) nos últimos `tracking.narrative_window_minutes` (30).
- Cada entrada grava:
  - `narrativa_mesmo_nome`: quantos têm o mesmo símbolo, normalizado como nas cópias (ADR 0028);
  - `narrativa_parecidos`: quantos têm um símbolo que contém o outro (ELON e ELONGUY, mínimo de 3 letras) ou uma palavra em comum no nome (mínimo de 4 letras, fora uma lista curta de palavras genéricas), sem contar os de mesmo símbolo;
  - `narrativa_primeiro`: 1 se nenhum token de mesmo símbolo foi criado antes deste dentro da janela.
- Até 50 mil tokens em memória, como proteção.

### C — DexScreener
- Seção `dexscreener` opcional no `lab.yaml`. Ausente, nada é consultado.
- Faz `GET {base_url}/orders/v1/solana/{mint}`, uma vez por token, com rate limit de 60/min e timeout de 5 s, e valida a resposta com Pydantic.
- Grava:
  - `dex` (`ok` ou `falhou`);
  - `dex_perfil_pago`: um `tokenProfile` que não foi cancelado nem recusado;
  - `dex_pedidos`: `tipo:status`;
  - `dex_boosts`: a soma dos boosts.
- O formato foi conferido ao vivo em 31/10: um token com perfil aprovado e outro com boost de 10.
- A compra não espera a consulta. O valor é o do momento da entrada: um perfil pago depois não aparece.

### Análise
- O `report regime` passa a dividir também por esses campos.

## Consequências

- Mais uma chamada externa por token operado, gratuita e sem chave. A URL leva só o mint, que vem decodificado da blockchain.
- O merge do `entry_metrics` agora acumula campos de fontes diferentes (metadata e DexScreener) sem um apagar o outro.
- Nenhuma regra de entrada muda. Usar qualquer um destes campos como filtro exige uma decisão do autor com dados de uma rodada e a validação na seguinte (protocolo do estudo, seção 4).
