# Database migrations

Alembic is the forward schema-migration tool for local SQLite and production
PostgreSQL. The application still calls `app.db.create_all_tables()` during
startup for backwards compatibility with existing installations; do not remove
that path until a separate cutover is approved.

## Commands

All commands accept `DATABASE_URL`. The Alembic environment converts the app's
async URLs (`sqlite+aiosqlite` and `postgresql+asyncpg`) to the synchronous
URLs Alembic needs automatically.

```bash
# Apply all migrations to a new database.
DATABASE_URL='sqlite+aiosqlite:///./safari_cases.db' \
  .venv/bin/python -m alembic upgrade head

# Inspect the revision recorded for a database.
DATABASE_URL='postgresql+asyncpg://user:password@host/database' \
  .venv/bin/python -m alembic current

# Detect ORM metadata that lacks a reviewed migration.
DATABASE_URL='sqlite+aiosqlite:///./safari_cases.db' \
  .venv/bin/python -m alembic check
```

`make db-upgrade`, `make db-current`, and `make db-check` provide the same
commands. Pass an alternate URL with `DATABASE_URL=...`.

Migrations are forward-only. There is deliberately no `make db-downgrade`
target, and the foundational baseline refuses downgrade requests. Restore a
verified backup rather than dropping tables from a database that may hold data.

## Existing deployments

`20260826_01` is a frozen, explicit DDL snapshot of the schema at commit
`57b4483`. It is **not** safe to run `upgrade` as a way to adopt Alembic on a
pre-existing database: the revision creates tables and will fail where they
already exist.

Before onboarding an existing production database, take a backup, record the
baseline without executing its DDL, then validate that the schema matches the
committed ORM metadata:

```bash
DATABASE_URL='postgresql+asyncpg://user:password@host/database' \
  .venv/bin/python -m alembic stamp 20260826_01
DATABASE_URL='postgresql+asyncpg://user:password@host/database' \
  .venv/bin/python -m alembic check
DATABASE_URL='postgresql+asyncpg://user:password@host/database' \
  .venv/bin/python -m alembic current
```

`alembic check` requires a database to be at the migration head, so stamping
is what enables this preflight for a legacy database. If the check reports
pending operations, investigate and reconcile the drift before deployment.

Do not use `stamp head` to bypass a later unapplied migration. Once a later
revision exists, stamp only `20260826_01`, then run `alembic upgrade head` to
apply the reviewed subsequent operations.

## Schema-diff and preflight workflow

1. Update ORM models and add an explicit revision. Autogenerate is a proposal,
   not an approval; inspect and edit generated DDL before committing it:

   ```bash
   DATABASE_URL='sqlite+aiosqlite:///./scratch.db' \
     .venv/bin/python -m alembic revision --autogenerate -m 'describe change'
   ```

2. Run `alembic upgrade head` against a fresh disposable SQLite database, then
   run `alembic check`. The check must report no new upgrade operations.
3. Compare the fresh migrated schema with a representative database initialized
   by `create_all_tables()` while that compatibility path remains in place.
4. Run the reviewed upgrade against PostgreSQL staging. Confirm `alembic
   current` reports the expected revision and retain the deployment backup until
   verification completes.

The baseline revision contains frozen operations only; it must never import ORM
metadata or call `Base.metadata.create_all()`/`drop_all()`. Future revisions
must likewise contain reviewed, explicit operations.
