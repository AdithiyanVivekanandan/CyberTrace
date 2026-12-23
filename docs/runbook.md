# Runbook

Run every command from the repository folder. You need Docker with Compose, `uv` and `make`.

## First time
1. `cp .env.example .env`, then fill `CYBERTRACE_ENVIRONMENT`, `CYBERTRACE_ALLOWED_ORIGINS`,
   `POSTGRES_PASSWORD`, every `*_PASSWORD` and `CYBERTRACE_CHECKPOINT_DIR`. Keep `.env` private.
2. `mkdir -p <checkpoint folder>` on another disk than the database.

## Start
1. `make up` starts PostgreSQL.
2. `make migrate` builds or upgrades both databases. Safe to repeat.
3. Each of these in its own terminal: `make seal`, `make relay`, `make gateway`, `make intake`,
   `make api`, `make worker`, `make reconciler`, `make capture`, `make browser`, `make dispatcher`.
   `gateway` needs a model server such as `ollama serve`. Start `dispatcher` last.

## Stop
1. Ctrl+C in each terminal, `dispatcher` first.
2. `make down`. The data stays in the Docker volume.

## Verify
`make verify` recomputes the evidence chain and compares it with the checkpoint. It ends with
`0 problem(s)`. Anything else: stop, keep the database and the checkpoint as they are, and find out
why. `unsealed` alone means that `make seal` has not run for five minutes.

## Backup
`make backup TO=<folder on another disk>` prints the new backup folder. It holds both databases, the
role passwords (hashed) and the checkpoint. Keep it private. Keep a copy of `.env` separately.

Every night, with cron:

    0 2 * * * cd <repository folder> && make backup TO=<folder>

Not in the backup: `.env` and the provider secrets folder.

## Restore
Restore into a new, empty server, on this machine or another. The script refuses a server that has
the databases already.

1. Copy the repository, the **original** `.env` and the backup folder. The restore brings back the old
   database passwords, so `.env` must match them. Point `CYBERTRACE_CHECKPOINT_DIR` to an empty folder.
2. `make up`
3. `make restore FROM=<backup folder>`
4. `CYBERTRACE_CHECKPOINT_DIR=<backup folder> make verify` must end with `0 problem(s)`.
5. `cp <backup folder>/checkpoint.json <new checkpoint folder>/`
6. `make migrate`, then start as above. The relay copies again whatever `case_db` was missing.

Messages that were waiting to be sent are canceled by the restore, because they may have been sent
after the backup. Look at the conversations before replying.

If you still have the old checkpoint file and it is newer than the backup, keep it: it shows how
much evidence the backup does not have.
