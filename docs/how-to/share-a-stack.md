# How-to: share a governed stack (J3)

Publish your stack so a teammate adopts the same governed configuration in one command.

## Export

```bash
mokata export                      # writes <path>/.mokata/mokata-stack.json
mokata export team-stack.json      # custom destination
```

This writes the current manifest as a shareable, valid artifact.

## Import + apply

```bash
mokata import team-stack.json --yes        # validate + apply
mokata import team-stack.json --yes --force  # overwrite an existing config
```

`mokata import` validates the file before it writes: an invalid manifest is rejected, and a
file that carries a secret is refused whole, with nothing written. Without `--yes` it asks you
to confirm at a terminal; `--yes` skips that question, and an agent with a shell can pass it too.
`--force` is required to overwrite an existing `.mokata/manifest.json`. A stack that changes a
setting mokata's gates or test runner trust needs your approval passphrase. For the full list of
what asks and what doesn't, see [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).

Programmatically: `export_manifest(surface, dest=...)`, `validate_shared(data)`,
`apply_manifest(root, data, assume_yes=..., force=...)`.
