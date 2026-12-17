---
upgrade: SK-3
host: review
nearest: review (the quality pass)
why_not: the quality pass reads the whole diff for every axis; this pass walks only the error paths, every one, and misses none
load_when: the change touches error handling, retries, fallbacks, defaults or logging
finds: swallowed-error, silent-fallback, log-and-continue, default-on-error
---

# Silent-failure audit (a review pass)

> **mokata Agent Skill.** A reference of `review`: run it when the change touches error handling,
> retries, fallbacks or defaults. Skip it for a refactor with no error path.

A silent failure is an error the program catches and then hides: the caller is told it worked.
List every error path the change adds or edits, then grade each one.

**Walk, in the diff:**
- every `except` / `catch` / `rescue` / `recover`, and every `.catch(` on a promise;
- every fallback: `or default`, `getattr(x, y, None)`, `dict.get(k, {})`, a retry loop that ends
  without raising;
- every default returned on error: `return None`, `return []`, `return 0`, `return True`;
- every log line followed by `continue`, `pass` or a normal return.

**Finding classes (report each with `path:line`):**
- **swallowed-error** — the error is caught and nothing is raised, returned or recorded. High.
- **silent-fallback** — the code falls back to another value or source and nobody can tell. Med,
  High when the fallback changes what the user sees.
- **log-and-continue** — the error is logged and execution carries on as if it succeeded. Med.
- **default-on-error** — the error becomes a normal-looking value (`None`, `[]`, `0`, `False`)
  that a caller cannot tell from a real result. High when the caller acts on it.

A path is NOT a finding when it re-raises, returns a typed error the caller must handle, or
records the failure where a human will see it (a refusal, a non-zero exit, a ledger row). Say
which of those it does. Uncertain? Report the lower severity and say what evidence would settle it.
