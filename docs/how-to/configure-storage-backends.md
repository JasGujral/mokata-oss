# How-to: configure storage backends & paths

mokata's memory backend and its on-disk paths are configurable per tool, so you can point
at a custom SQLite location or a hosted Postgres database — without hand-editing JSON. Backends
are selected through the capability router; what you configure here is each backend's
**parameters**.

> **Two stores, one shape.** The canonical memory store is **local SQLite** or **your team's one
> Postgres DSN**. The Obsidian and native-memory backends were **REMOVED in 0.0.18** — see
> [below](#obsidian-and-native-memory-removed-in-0018).

> **Defaults are unchanged when you set nothing.** Out of the box, memory lives in
> `.mokata/temp_local/memory/memory.db` (SQLite, stdlib, zero dependencies). Everything below is opt-in.

## Set config with `mokata config`

```bash
mokata config get tools.sqlite.config.path          # read a value
mokata config set tools.sqlite.config.path <value>  # update it
```

`config set` previews the old→new change, waits for your confirmation (`--yes` skips the
prompt), validates the resulting manifest, and **refuses a secret** before writing. A key that
mokata's gates or test runner trust also needs your approval passphrase. The manifest stays a
committed, reviewable artifact.

## Custom SQLite path

```bash
mokata config set tools.sqlite.config.path ~/data/mokata-memory.db
```

`~` is expanded. The parent directory is created on first use.

## Obsidian and native-memory — REMOVED in 0.0.18

!!! danger "These backends are gone, and your data is not"
    `obsidian` and `native-memory` were deprecated in 0.0.15 and **REMOVED in mokata 0.0.18**.
    They are no longer memory backends, no longer detected, and no longer migration channels.

    **Your notes are still on disk.** If you used the Obsidian backend, they are markdown files in
    the vault directory.

    **If your repo's manifest still names one**, mokata tells you rather than serving you
    an empty store:

    * with data behind it, every command **refuses**, names the vault directory, and names the
      remedy — it will not hand back an empty store instead;
    * with nothing behind it, mokata says so once per repo and carries on with the SQLite floor.

    **To bring the items into the canonical store**, run the migration under the last release
    that shipped it, then upgrade again:

    ```bash
    pip install 'mokata==0.0.17'
    mokata migrate obsidian          # or: mokata migrate native-memory
    pip install -U mokata
    ```

    **To carry on without them**, drop the entry from the chain:

    ```bash
    mokata config set memory_store sqlite
    ```

## Hosted Postgres (opt-in, remote)

A hosted Postgres store is an **opt-in** remote backend. Setting it up takes three steps:

1. **The DSN comes from an environment variable — never inline.** You store the *name* of the
   env var in the manifest, and the DSN itself in your shell/secret manager:

   ```bash
   export MOKATA_PG_DSN="postgresql://user:password@db.example.com:5432/mokata"
   mokata reconfigure --add postgres        # put postgres into the memory_store chain (asks first)
   mokata config set tools.postgres.config.dsn_env MOKATA_PG_DSN
   ```

   The `reconfigure --add` comes first: until the chain names `postgres`, the manifest has no
   `tools.postgres` entry and `config set` refuses the key (the manifest would be invalid).

   If you try to put a DSN with credentials *into* the manifest, the secret scan refuses the
   write:

   ```bash
   mokata config set tools.postgres.config.dsn "postgresql://u:pw@host/db"
   # → refused — secret detected (reference an env var instead, e.g. config.dsn_env)
   ```

2. **Install the optional driver:** `pip install "mokata[postgres]"` (the `psycopg` extra).

3. **Provision the shared schema once:** `mokata team init`. mokata **never runs DDL at runtime** —
   `team init` is the sole owner of it — so the tables must already exist. The upside is that your
   everyday runtime role needs **no `CREATE` and no table ownership**: a DML-only role is enough
   (see [team setup](team-setup.md#least-privilege-the-runtime-role-needs-no-ddl)).

The Postgres backend **degrades to the SQLite floor** — never a hard failure — if `dsn_env` is
unset, the env var is empty, `psycopg` isn't installed, the database is unreachable, or the shared
schema is absent / out of the version range this build serves.

**A fallback names itself.** A degrade names its failure class and the exact fix (e.g. *run
`mokata team init` to provision the shared schema*), and it is **remembered** — `mokata doctor`
reports what fell back to a floor this session, so you never believe you're reading a shared store
while you're actually reading local SQLite.

### Trust caveats

- **A remote store is explicit wiring.** A hosted Postgres is only reached when you configure
  the DSN variable (`dsn_env`, default `MOKATA_PG_DSN`) and install the driver; the full list of what can leave the machine is in
  [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).
- **A hosted store is an adopted external tool.** A memory write that goes through a staging MCP
  tool is proposed and commits only against an approval minted with `mokata approve <id>`, and
  the secret scan refuses a secret even then. The [trust dial](configure-a-profile.md) sets how
  freely a tool may write; today it is **enforced on the MCP write surface** (`read-only` there
  is a configuration bound, not a missing approval).
- **Provenance is preserved.** Memory carries its origin; putting it in a shared DB doesn't
  strip that.

## See also

- [Reference: manifest & configuration](../reference/manifest.md) — the `config` block per tool.
- [Using and healing memory](../concepts/memory.md#using-and-healing-memory) — what's stored and how healing surfaces changes.
- [Configure a profile](configure-a-profile.md) — which backends each profile wires.
