# Runbook — Empacotar o projeto em .zip

Para enviar o projeto a outra pessoa sem dar acesso ao repositório (ADR 0032).

**Regra:** o pacote leva só o que está versionado no Git. Nunca compacte a pasta do projeto pelo explorador de arquivos, porque ela tem `secrets/` (senhas e chaves), `data/` (bancos do laboratório), `backups/` e `.venv/`.

## Gerar

Sempre a partir de uma **tag**, para saber exatamente qual versão foi enviada:

```bash
git archive --format=zip --prefix=botsolana/ -o botsolana-v0.3.2.zip v0.3.2
```

- `git archive` só inclui arquivos versionados. Ficam de fora `secrets/*` (menos o `README.md` e o `.gitkeep`), `data/`, `backups/`, `.venv/` e `.git/`.
- Os finais de linha saem em LF (`.gitattributes`), então os scripts `.sh` funcionam no Docker mesmo que o pacote seja gerado no Windows.
- O `--prefix` coloca tudo dentro de uma pasta `botsolana/` no zip.

No Windows sem `git` no PATH, use o Git do GitHub Desktop:

```powershell
& "$env:LOCALAPPDATA\GitHubDesktop\app-<versão>\resources\app\git\cmd\git.exe" archive --format=zip --prefix=botsolana/ -o botsolana-v0.3.2.zip v0.3.2
```

## Conferir antes de enviar

A pasta `secrets/` do pacote só pode ter `README.md` e `.gitkeep`, e não pode haver `data/`, `.env` nem dump de banco.

```powershell
# Windows (PowerShell)
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead("$PWD\botsolana-v0.3.2.zip")
$zip.Entries.FullName | Where-Object { $_ -match '/(secrets|data|backups)/.|\.env|\.dump$|\.sqlite' }
$zip.Dispose()
```

```bash
# macOS / Linux
unzip -l botsolana-v0.3.2.zip | grep -E '/(secrets|data|backups)/.|\.env|\.dump$|\.sqlite'
```

Saída esperada: só `botsolana/secrets/README.md` e `botsolana/secrets/.gitkeep`. Qualquer outra linha é motivo para não enviar.

## O que dizer a quem recebe

- Começar pelo `README.md` (seções "Pré-requisitos" e "Primeira vez").
- Gerar os próprios segredos e usar a própria chave da Helius. Nada disso vai no pacote.
- O laboratório roda sem Docker e sem chave.
- Na stack completa, revisar `collector.windows` e `collector.test_wallet.address` no `config/config.yaml` (a carteira de teste vem desligada).
- O projeto não opera com dinheiro real, e não há código para isso.
