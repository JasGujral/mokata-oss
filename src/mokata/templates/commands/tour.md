---
name: tour
description: mokata · A 60-second read-only demo — a graph query (a recently changed function and its real callers), a memory recall, and a gate catch, on your own code. Writes nothing.
argument-hint: ""
allowed-tools: Bash, Read
group: discovery
---

# mokata · tour (mokata on this repo's own code)

You are showing the user what mokata does on **their** code. It is **read-only** and offline: it
picks a function changed recently in this repo, shows who calls it, shows the newest decision
mokata remembers, and shows the secret gate catching a planted example key. Nothing is written.

## 1. Run it

On the plugin route (`cat ~/.mokata/plugin-root` → `ROOT`), run with the Bash tool's `timeout` set
to `600000` (one streamed pass over the source files; seconds on most repos):

```bash
MOKATA_VIA_PLUGIN=1 sh "$ROOT/src/mokata/hooks/mokata-launch" tour --path .
```

With a `mokata` CLI on PATH instead:

```bash
mokata tour --path .
```

The same tour is the read-only `tour` MCP tool.

## 2. Show it

Show the output **verbatim**. Each part says what it is based on: the code graph when its index is
built, otherwise the lexical floor (and what builds the graph). Do not restate it as more certain
than its label.

## 3. Next step

`/mokata:brainstorm` starts the first governed change.
