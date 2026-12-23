# Database Migration Guide

How to apply the [schema changes](Database-Schema.md) to the existing PostgreSQL database. Run all commands in PowerShell from the project folder.

## 1. Before you start

1. Stop anything that writes to the scheme tables, including the old transformer project.
2. Run `uv sync` to install the packages.
3. Set `DATABASE_URL` in `.env`, using `.env.example` as the pattern. The user must own the scheme tables.

## 2. Run the migration

| Step | Command | Changes data? |
| --- | --- | --- |
| 1. Check | `uv run python -m app.database.migrate check` | No |
| 2. Rehearse | `uv run python -m app.database.migrate upgrade --dry-run` | No; everything is undone at the end |
| 3. Migrate | `uv run python -m app.database.migrate upgrade` | Yes; saves a backup first |
| 4. Verify | `uv run python -m app.database.migrate verify` | No |

Continue only if the previous step shows no `ERROR`. If `pg_dump` is not found, add `--pg-bin "C:\Program Files\PostgreSQL\18\bin"`.

**Expected result for the December 2026 data**

| Check | Value |
| --- | --- |
| Rows in each of the three tables | 1,527 before and after |
| Schemes with an implementing district | 515 |
| Sources with a common scheme ID | 1,527 |
| Links marked failed | 459 |

## 3. Safety

- **One transaction:** any error or failed check undoes everything.
- **Backup:** a full dump is saved in `backups/` and checked for readability. Git ignores this folder.
- **Unchanged data:** checksums confirm that every column not meant to change is identical.
- **Old values:** removed and rewritten values are kept in `backup_0002_schemes` and `backup_0002_sources`.
- **Safe to rerun:** once applied, the command only verifies.
- **Locks:** the scheme tables are locked during steps 2 and 3. It stops if it cannot get the lock within 10 seconds.

## 4. Undo

**Roll back the schema:**

```powershell
uv run python -m app.database.migrate rollback --yes
```

This saves another backup, restores the old columns and values, and keeps rows added since. Later edits to the restored columns are lost.

**Restore the full backup** into a new, empty database, if ever needed:

```powershell
createdb -U postgres sahayak_restored
pg_restore -U postgres -d sahayak_restored backups\FILE_NAME.dump
```

## 5. After the migration

- Load data only with this project: `uv run python -m app.ingestion.load RESULT.json --csv-dir FOLDER` previews; add `--insert` to write. The old loader no longer works with the new columns.
- Use `--exclude` for the five test rows in the Maharashtra file (IDs 82–86).
- Keep the two `backup_0002_*` tables until you are sure no rollback is needed. Rollback depends on them.

## 6. Tests

```powershell
uv run pytest
```

Database tests are skipped unless `TEST_DATABASE_URL` points to an **empty, throwaway** database with pgvector available. Never use the real one.
