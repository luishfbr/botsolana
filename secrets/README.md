# secrets/

Arquivos de segredo locais, montados nos containers como Docker secrets em `/run/secrets/<nome>`.

**Nada nesta pasta é versionado**, exceto este README e o `.gitkeep`. Cada arquivo contém apenas o valor do segredo, sem quebra de linha no final.

Os segredos necessários em cada fase serão listados aqui conforme forem criados. Nas Fases 0 a 2 nunca existe chave privada de carteira.
