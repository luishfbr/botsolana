# Backup do banco

A base histórica (objetivo 1) só existe no volume `pgdata` do Docker. Se o volume ou o disco se perderem, sem backup os dados se perdem junto.

## Fazer um backup

```sh
sh scripts/backup_db.sh
```

- Gera `backups/botsolana-AAAAMMDDTHHMMSSZ.dump` (`pg_dump` em formato custom, comprimido). A pasta fica fora do Git e da imagem Docker.
- Pode rodar com tudo no ar: não para nenhum serviço.
- Precisa de um shell `sh`: Linux, macOS, WSL 2 ou o Git Bash no Windows.
- O script confere o arquivo com `pg_restore --list` antes de dar o backup por completo.
- O dump não tem segredos: as senhas dos papéis não entram no `pg_dump` de um banco. Ele tem os dados de mercado e as transações da carteira de teste, que já são públicos na blockchain.
- Nenhum backup antigo é apagado: a limpeza é manual.

**Frequência recomendada:** uma vez por dia durante a janela de coleta, e antes de qualquer deploy que rode migração. Para uma cópia fora do computador, copie o arquivo para onde preferir, como um disco externo ou a nuvem.

## Conferir um backup sem mexer no banco

Restaure num Postgres descartável e conte as linhas:

```sh
docker run -d --rm --name restore-check -e POSTGRES_PASSWORD=descartavel postgres:17-alpine
sleep 5
docker exec restore-check createdb -U postgres check
docker exec -i restore-check pg_restore -U postgres -d check --no-owner --no-acl < backups/<arquivo>.dump
docker exec restore-check psql -U postgres -d check -c "SELECT count(*) FROM botsolana.token_snapshots"
docker rm -f restore-check
```

## Restaurar no banco do sistema

Só depois de perder o volume. Isso para a coleta, então registre o motivo.

1. Pare os serviços que gravam: `docker compose stop collector screener paper dashboard`.
2. Se o volume foi perdido, suba só o banco (`docker compose up -d db`): o `01-roles.sh` recria os papéis.
3. Restaure como administrador, dentro do container:

   ```sh
   docker compose exec -T db sh -c \
       'PGPASSWORD="$(cat /run/secrets/db_admin_password)" pg_restore -h 127.0.0.1 -U postgres -d botsolana --clean --if-exists' \
       < backups/<arquivo>.dump
   ```

4. Rode as migrações que vieram depois do backup (`docker compose up migrate`) e suba os serviços.
5. O tempo entre o backup e a restauração fica sem dados. Registre-o como lacuna, porque o coletor só registra o que vê.
