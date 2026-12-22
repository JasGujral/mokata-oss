"""SE.S1/S2 — skill-triggering evals: the corpus, the deterministic CI gate, and the replay check.

Claude Code decides whether to invoke a skill (or a model-invocable command) from the listing text:
the skill's name, its `description` and its `when_to_use`, truncated at 1,536 characters. A skill
that never triggers is dead weight; one that triggers on the wrong request is worse. This module
grades that surface WITHOUT a model, an API key or a network, so it can gate every CI run.

THE UNITS are DERIVED, never typed: every `<skills>/<name>/SKILL.md` and every `<commands>/<name>.md`
under the directories `.claude-plugin/plugin.json` names. A name present in both is one unit (and
the two frontmatters must agree, or Claude is shown two triggers for one name).

THE CORPUS (`evals/skill_triggers/corpus/<unit>.json`), one file per unit:
    triggers   phrases copied VERBATIM from the unit's listing text — the phrases recorded
               positives rely on;
    positive   >= 5 prompts that must trigger the unit;
    near_miss  >= 5 prompts that must NOT trigger it; >= 1 of them names `expect`, the unit that
               should win instead (a cross-skill confusion).

THE DETERMINISTIC GATE (`python scripts/skill_evals.py gate`, run by ci.yml's `skill-evals` job):
  (a) a lint of the listing text — present, within the 1,536-char cap, `Engage when` + `Do NOT`
      shape, skill/command twins agree, every corpus trigger still verbatim present, and no two
      units' trigger vocabularies overlap past OVERLAP_MAX (IDF-weighted Jaccard);
  (b) the corpus against a LEXICAL selector model (IDF-weighted stem + bigram overlap with the
      `Engage when` half, a penalty for the `Do NOT` half): a positive keeps its unit in the top
      POSITIVE_MAX_RANK; a near-miss never contains every word of one of the unit's triggers; a
      confusion's expected unit outranks the unit;
  (c) REPLAY MOCKS (`evals/skill_triggers/replay/decisions.json`): recorded triggering decisions,
      prompt -> chosen unit, each with the trigger phrases it relied on and the lexical score/rank
      snapshot at record time. A description edit that removes a phrase a recorded positive relied
      on, or drags a recorded positive out of the top ranks, or lifts a recorded near-miss to the
      top, is red.

WHAT THE GATE PROVES, AND WHAT IT CANNOT (stated, because a green gate is easy to over-read):
  PROVES   every shipped unit has a corpus; its listing text is well-formed and under the cap; the
           phrases its recorded decisions relied on are still there; no two units have drifted into
           the same vocabulary; the corpus still separates under a fixed, inspectable lexical model.
  CANNOT   prove Claude will choose the skill. Claude's selection is a model judgement over the
           whole listing, sensitive to model version, other installed plugins and conversation
           context. The lexical model is a proxy that catches the regressions a description EDIT
           causes (a removed phrase, a vocabulary collision); it cannot see paraphrase, intent or
           model drift. That is the live tier's job: `scripts/skill_evals_live.py`, owner-run at
           the cut on the owner's own Claude Code login (never CI, never an API key), which runs
           the same corpus through `claude plugin eval` / `claude -p` and re-records the replay
           fixtures from real decisions.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EVAL_DIR = os.path.join("evals", "skill_triggers")
CORPUS_DIR = os.path.join(EVAL_DIR, "corpus")
REPLAY_FILE = os.path.join(EVAL_DIR, "replay", "decisions.json")
#: R1 (0.0.31) — CLI commands are a SECOND corpus kind under the same rules (they are never in
#: Claude's listing, so the listing lint D1-D4/D6 has nothing to grade; D5 and C1-C4/P1/N1/N2 do).
CLI_CORPUS_DIR = os.path.join(EVAL_DIR, "cli")
#: The router's measured floors, FLOOR/MARGIN (chosen on development data) and the RT-4 listing.
FLOOR_FILE = os.path.join(EVAL_DIR, "router_floor.json")
#: The verifier's held-out set. Opened only by `route --record` and test_r1_router_heldout.py.
HELDOUT_FILE = os.path.join(EVAL_DIR, "heldout", "route-heldout.json.gz")
#: The builder's own off-topic development prompts (never the held-out set's).
DEV_OFFTOPIC_FILE = os.path.join(EVAL_DIR, "router_dev_offtopic.json")

#: Claude Code truncates `description` + `when_to_use` at this many characters in the listing.
LISTING_CAP = 1536
#: A description shorter than this cannot say what the unit does AND when to use it.
MIN_DESCRIPTION = 30
MIN_POSITIVE = 5
MIN_NEAR_MISS = 5
MIN_CONFUSION = 1
#: A positive must keep its unit within this many places of the top under the lexical model.
POSITIVE_MAX_RANK = 3
#: Max IDF-weighted Jaccard between two units' `Engage when` vocabularies. MEASURED, not chosen:
#: the highest pair on the 0.0.26 tree is reported by `overlap` (see the stage report); this
#: ceiling sits above it with headroom, and a clone of one unit's text into another is ~1.0.
OVERLAP_MAX = 0.5
#: A recorded decision's lexical score may move this far (fraction) before the replay check reds.
REPLAY_DRIFT = 0.5
#: Live tier pass-rate threshold recorded for the cut (owner-run; see skill_evals_live.py).
LIVE_THRESHOLD = 0.8

UNIT_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
NEGATION = re.compile(r"\bdo not\b", re.I)

# The scorer lives in the package (R1, 0.0.31: the router and this gate share ONE scorer). This
# checkout's own `src/` wins over any installed mokata, so the gate grades the tree it ships in.
if os.path.isdir(os.path.join(ROOT, "src", "mokata")) and os.path.join(ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "src"))
from mokata.skill_router import (CLAUSE, NEGATION_WORD, PREFIX, STOPWORDS, Model,  # noqa: E402,F401
                                 Unit, bigrams, stem, tokens)


# ---------------------------------------------------------------------------------------------
# Units — derived from the plugin manifest's skills/commands directories.
# ---------------------------------------------------------------------------------------------

def _frontmatter(md: str) -> Dict[str, str]:
    """The same small `key: value` shape `mokata.agent_skills.parse_frontmatter` reads."""
    try:
        from mokata.agent_skills import parse_frontmatter
    except ImportError:          # pragma: no cover - only when src/ is not importable
        sys.path.insert(0, os.path.join(ROOT, "src"))
        from mokata.agent_skills import parse_frontmatter
    return parse_frontmatter(md)


def plugin_dirs(root: str) -> Tuple[str, str]:
    """(skills dir, commands dir), absolute, read from `.claude-plugin/plugin.json`."""
    with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    return (os.path.normpath(os.path.join(root, manifest["skills"])),
            os.path.normpath(os.path.join(root, manifest["commands"])))


def _rel(root: str, path: str) -> str:
    return os.path.relpath(path, root).replace(os.sep, "/")


def load_units(root: str = ROOT) -> Dict[str, Unit]:
    skills_dir, commands_dir = plugin_dirs(root)
    found: Dict[str, List[Tuple[str, str, Dict[str, str]]]] = {}
    if os.path.isdir(skills_dir):
        for name in sorted(os.listdir(skills_dir)):
            path = os.path.join(skills_dir, name, "SKILL.md")
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as fh:
                    found.setdefault(name, []).append(("skill", path, _frontmatter(fh.read())))
    if os.path.isdir(commands_dir):
        for fname in sorted(os.listdir(commands_dir)):
            if fname.endswith(".md"):
                path = os.path.join(commands_dir, fname)
                with open(path, encoding="utf-8") as fh:
                    found.setdefault(fname[:-3], []).append(("command", path, _frontmatter(fh.read())))
    units: Dict[str, Unit] = {}
    for name, entries in sorted(found.items()):
        fm = entries[0][2]
        key = lambda e: (e[2].get("description", ""), e[2].get("when_to_use", ""))  # noqa: E731
        units[name] = Unit(
            name=name, kinds=[e[0] for e in entries], paths=[_rel(root, e[1]) for e in entries],
            description=fm.get("description", ""), when_to_use=fm.get("when_to_use", ""),
            twins_agree=len({key(e) for e in entries}) == 1)
    return units


def entry_hosts(root: str = ROOT) -> Dict[str, str]:
    """{entry unit: host} from the `entry_of:` front-matter key (0.0.31 S0: `bug` -> `debug`)."""
    _skills, commands_dir = plugin_dirs(root)
    out: Dict[str, str] = {}
    if os.path.isdir(commands_dir):
        for fname in sorted(os.listdir(commands_dir)):
            if fname.endswith(".md"):
                with open(os.path.join(commands_dir, fname), encoding="utf-8") as fh:
                    host = _frontmatter(fh.read()).get("entry_of")
                if host:
                    out[fname[:-3]] = host
    return out


def _norm_phrase(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[`*\"'“”‘’]", "", text)).strip().lower()


def phrase_present(phrase: str, text: str) -> bool:
    return _norm_phrase(phrase) in _norm_phrase(text)


# ---------------------------------------------------------------------------------------------
# Corpus + replay.
# ---------------------------------------------------------------------------------------------

def load_corpus(root: str = ROOT, corpus_dir: str = CORPUS_DIR) -> Dict[str, dict]:
    d = os.path.join(root, corpus_dir)
    out: Dict[str, dict] = {}
    if os.path.isdir(d):
        for fname in sorted(os.listdir(d)):
            if fname.endswith(".json"):
                with open(os.path.join(d, fname), encoding="utf-8") as fh:
                    out[fname[:-5]] = json.load(fh)
    return out


def iter_cases(corpus: Dict[str, dict]) -> Iterable[dict]:
    """Every corpus prompt as {target, kind, prompt, expect}; kind in positive|near_miss."""
    for target, entry in sorted(corpus.items()):
        for p in entry.get("positive", []):
            yield {"target": target, "kind": "positive", "prompt": p, "expect": target}
        for nm in entry.get("near_miss", []):
            yield {"target": target, "kind": "near_miss", "prompt": nm["prompt"],
                   "expect": nm.get("expect")}


def load_replay(root: str = ROOT) -> dict:
    path = os.path.join(root, REPLAY_FILE)
    if not os.path.isfile(path):
        return {"source": "absent", "decisions": []}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def relied_on(prompt: str, unit: str, corpus: Dict[str, dict]) -> List[str]:
    """The unit's corpus triggers that share a content word with the prompt."""
    ps = set(tokens(prompt))
    return [t for t in corpus.get(unit, {}).get("triggers", []) if ps & set(tokens(t))]


def make_decision(case: dict, chosen: Optional[str], model: Model, corpus: Dict[str, dict],
                  **extra) -> dict:
    """A replay record: the decision plus what the current descriptions say about it."""
    target = case["target"]
    rec = {"target": target, "kind": case["kind"], "prompt": case["prompt"],
           "expect": case["expect"], "chosen": chosen,
           "relied_on": relied_on(case["prompt"], chosen, corpus) if chosen else [],
           "lexical": {"target_score": model.score(case["prompt"], target),
                       "target_rank": model.rank(case["prompt"], target)}}
    rec.update(extra)
    return rec


def seed_replay(root: str = ROOT) -> dict:
    """Replay fixtures from the corpus EXPECTATIONS (chosen = what the case says should win).

    Labelled `source: "seed"` and never presented as a recording: they arm the replay check
    (relied-on phrases, lexical snapshot) until the first live run replaces them."""
    units = load_units(root)
    corpus = load_corpus(root)
    model = Model(units)
    decisions = [make_decision(c, c["expect"], model, corpus) for c in iter_cases(corpus)]
    return {"source": "seed",
            "note": "corpus expectations, not live decisions; re-record with "
                    "scripts/skill_evals_live.py (owner-run, own Claude Code login)",
            "decisions": decisions}


def write_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False, sort_keys=False)
        fh.write("\n")


# ---------------------------------------------------------------------------------------------
# The gate.
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Finding:
    check: str
    unit: str
    detail: str

    def line(self) -> str:
        return f"[{self.check}] {self.unit}: {self.detail}"


@dataclass
class Report:
    findings: List[Finding] = field(default_factory=list)
    stats: Dict[str, object] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.findings

    def add(self, check: str, unit: str, detail: str) -> None:
        self.findings.append(Finding(check, unit, detail))


def lint(units: Dict[str, Unit], corpus: Dict[str, dict], model: Model, rep: Report) -> None:
    for name, u in units.items():
        if not UNIT_NAME.match(name):
            rep.add("D0-name", name, "unit name is not lowercase [a-z0-9-]")
        if not u.description.strip():
            rep.add("D1-description", name, "no description: Claude has nothing to select on")
        elif len(PREFIX.sub("", u.description)) < MIN_DESCRIPTION:
            rep.add("D1-description", name, f"description under {MIN_DESCRIPTION} chars")
        if len(u.listing) > LISTING_CAP:
            rep.add("D2-listing-cap", name,
                    f"description+when_to_use is {len(u.listing)} chars > {LISTING_CAP}: "
                    "Claude Code truncates the tail")
        if u.when_to_use:
            if "engage when" not in u.when_to_use.lower():
                rep.add("D3-trigger-shape", name, "when_to_use has no 'Engage when' trigger clause")
            if not NEGATION.search(u.when_to_use):
                rep.add("D3-trigger-shape", name, "when_to_use has no 'Do NOT' boundary clause")
        if not u.twins_agree:
            rep.add("D4-twins", name, "skill and command of the same name have different "
                    "description/when_to_use: " + ", ".join(u.paths))
        for trig in corpus.get(name, {}).get("triggers", []):
            if not phrase_present(trig, u.listing):
                rep.add("D5-trigger-removed", name,
                        f"corpus trigger {trig!r} is no longer in the listing text")
    worst = model.overlaps()
    rep.stats["overlap_max"] = worst[0] if worst else None
    for ov, a, b in worst:
        if ov <= OVERLAP_MAX:
            break
        rep.add("D6-overlap", f"{a}~{b}", f"trigger vocabulary overlap {ov} > {OVERLAP_MAX}")


def check_corpus(units: Dict[str, Unit], corpus: Dict[str, dict], model: Model,
                 rep: Report, *, corpus_dir: str = CORPUS_DIR,
                 known: Optional[Iterable[str]] = None,
                 entries: Optional[Dict[str, str]] = None) -> None:
    """One corpus kind against its units: the 5/5/1 counts, no file without a unit and no unit
    without a file, positives in the top ranks, near-misses never carrying a whole trigger, and
    every confusion's expected unit outranking the target. `known` (default: `units`) is the set a
    confusion's `expect` may name — the CLI kind's rivals are every routable unit."""
    known = set(units) if known is None else set(known)
    for name in units:
        if name not in corpus:
            rep.add("C1-no-corpus", name, f"no {corpus_dir}/{name}.json: every shipped "
                    "skill/command needs eval cases")
    seen: Dict[str, str] = {}
    for name, entry in corpus.items():
        if name not in units:
            rep.add("C2-stale-corpus", name, "corpus for a unit the plugin no longer ships")
            continue
        pos, nms = entry.get("positive", []), entry.get("near_miss", [])
        conf = [n for n in nms if n.get("expect")]
        if len(entry.get("triggers", [])) < 1:
            rep.add("C3-counts", name, "no triggers")
        if len(pos) < MIN_POSITIVE:
            rep.add("C3-counts", name, f"{len(pos)} positives < {MIN_POSITIVE}")
        if len(nms) < MIN_NEAR_MISS:
            rep.add("C3-counts", name, f"{len(nms)} near-misses < {MIN_NEAR_MISS}")
        if len(conf) < MIN_CONFUSION:
            rep.add("C3-counts", name, f"{len(conf)} cross-skill confusions < {MIN_CONFUSION}")
        for p in pos + [n["prompt"] for n in nms]:
            if p in seen and seen[p] != name:
                rep.add("C4-duplicate", name, f"prompt also in {seen[p]}: {p!r}")
            seen[p] = name
    top1 = {"positive": [0, 0], "near_miss": [0, 0]}
    for case in iter_cases(corpus):
        t, p = case["target"], case["prompt"]
        if t not in units:
            continue
        first = model.ranking(p)[0][0]
        tally = top1[case["kind"]]
        tally[0] += (first == t) if case["kind"] == "positive" else (first != t)
        tally[1] += 1
        if case["kind"] == "positive":
            r = model.rank(p, t)
            host = (entries or {}).get(t)
            if host and (r > POSITIVE_MAX_RANK or model.score(p, t) <= 0):
                r = model.rank(p, host)      # an entry's positive may land on its host (S0)
                t = host
            if r > POSITIVE_MAX_RANK or model.score(p, t) <= 0:
                top = ", ".join(f"{n}={s}" for n, s in model.ranking(p)[:3])
                rep.add("P1-positive-unmatched", t,
                        f"rank {r} > {POSITIVE_MAX_RANK} for {p!r} (top: {top})")
            continue
        ps = set(tokens(p))
        for trig in corpus[t].get("triggers", []):
            ts = set(tokens(trig))
            if ts and ts <= ps:
                rep.add("N1-near-miss-matches-trigger", t,
                        f"near-miss {p!r} contains every word of trigger {trig!r}")
        x = case["expect"]
        if x:
            if x not in known:
                rep.add("N2-confusion", t, f"expect {x!r} is not a shipped unit ({p!r})")
            elif model.score(p, x) <= model.score(p, t):
                rep.add("N2-confusion", t, f"{x} ({model.score(p, x)}) does not outrank {t} "
                        f"({model.score(p, t)}) for {p!r}")
    # Informational, not gated: how sharply the lexical model separates the corpus at top-1.
    key = "" if corpus_dir == CORPUS_DIR else "cli_"
    rep.stats[key + "lexical_positive_top1"] = f"{top1['positive'][0]}/{top1['positive'][1]}"
    rep.stats[key + "lexical_near_miss_not_top1"] = (f"{top1['near_miss'][0]}/"
                                                     f"{top1['near_miss'][1]}")


def check_replay(units: Dict[str, Unit], corpus: Dict[str, dict], model: Model, replay: dict,
                 rep: Report, entries: Optional[Dict[str, str]] = None) -> None:
    cases = {(c["target"], c["kind"], c["prompt"]) for c in iter_cases(corpus)}
    decisions = replay.get("decisions", [])
    recorded = set()
    passed = 0
    for d in decisions:
        t, p = d["target"], d["prompt"]
        recorded.add((t, d["kind"], p))
        if (t, d["kind"], p) not in cases:
            rep.add("R1-stale-replay", t, f"recorded decision for a prompt not in the corpus: "
                    f"{p!r} (re-record with skill_evals_live.py, or drop the record)")
            continue
        if t not in units:
            rep.add("R1-stale-replay", t, f"recorded decision for a unit the plugin no longer "
                    f"ships: {p!r} (re-record with skill_evals_live.py, or drop the record)")
            continue
        chosen = d.get("chosen")
        if chosen and chosen not in units:
            rep.add("R1-stale-replay", t, f"recorded choice {chosen!r} is no longer shipped")
            continue
        good = (chosen == t) if d["kind"] == "positive" else (chosen != t)
        passed += good
        for phrase in d.get("relied_on", []):
            if chosen in units and not phrase_present(phrase, units[chosen].listing):
                rep.add("R2-relied-phrase-removed", chosen,
                        f"recorded choice for {p!r} relied on {phrase!r}, which the "
                        "description no longer contains")
        snap = d.get("lexical", {})
        score, rank = model.score(p, t), model.rank(p, t)
        if d["kind"] == "positive" and (entries or {}).get(t):
            rank = min(rank, model.rank(p, entries[t]))    # an entry's host answers for it (S0)
        if d["kind"] == "positive" and good:
            floor = snap.get("target_score", 0) * (1 - REPLAY_DRIFT)
            if rank > POSITIVE_MAX_RANK or score < floor:
                rep.add("R3-recorded-positive-drifted", t,
                        f"{p!r} was chosen at record time (score {snap.get('target_score')}, "
                        f"rank {snap.get('target_rank')}); now score {score}, rank {rank}")
        elif d["kind"] == "near_miss" and good:
            was = snap.get("target_score", 0)
            ceiling = was + abs(was) * REPLAY_DRIFT + 1.0
            if (rank == 1 and snap.get("target_rank", 1) != 1) or score > ceiling:
                rep.add("R4-recorded-near-miss-drifted", t,
                        f"{p!r} was correctly NOT routed here at record time (score "
                        f"{snap.get('target_score')}, rank {snap.get('target_rank')}); now "
                        f"score {score}, rank {rank}")
    missing = len(cases - recorded)
    rep.stats["replay_source"] = replay.get("source", "unknown")
    rep.stats["replay_decisions"] = len(decisions)
    rep.stats["replay_pass_rate"] = round(passed / len(decisions), 4) if decisions else None
    rep.stats["replay_unrecorded_cases"] = missing
    if decisions and replay.get("source") != "live":
        rep.notes.append(f"replay fixtures are source={replay.get('source')!r}: corpus "
                         "expectations, NOT live recordings — the owner re-records them at the "
                         "cut with scripts/skill_evals_live.py")
    if missing:
        rep.notes.append(f"{missing} corpus case(s) have no recorded decision yet — recorded at "
                         "the next live run (scripts/skill_evals_live.py); not a gate failure")


def gate(root: str = ROOT) -> Report:
    units = load_units(root)
    corpus = load_corpus(root)
    model = Model(units)
    rep = Report()
    rep.stats["units"] = len(units)
    rep.stats["cases"] = sum(1 for _ in iter_cases(corpus))
    lint(units, corpus, model, rep)
    check_corpus(units, corpus, model, rep, entries=entry_hosts(root))
    check_replay(units, corpus, model, load_replay(root), rep, entries=entry_hosts(root))
    check_cli_kind(root, rep)
    check_upgrades(units, corpus, model, rep, root)
    return rep


#: 0.0.31 S1 — one trigger corpus per skills upgrade (`upgrades/<id>.json`: `upgrade`, `host`,
#: `positive` (>= 10), `near_miss` (>= 10)). Positives rank the host top-3; near-misses never put
#: the host first; no prompt repeats a unit corpus prompt (the host's own positives keep passing
#: under the unit gate above).
UPGRADES_DIR = os.path.join(EVAL_DIR, "upgrades")
MIN_UPGRADE_CASES = 10


def load_upgrades(root: str = ROOT) -> Dict[str, dict]:
    d = os.path.join(root, UPGRADES_DIR)
    out: Dict[str, dict] = {}
    for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if fn.endswith(".json"):
            with open(os.path.join(d, fn), encoding="utf-8") as fh:
                out[fn[:-len(".json")]] = json.load(fh)
    return out


def check_upgrades(units: Dict[str, Unit], corpus: Dict[str, dict], model: Model, rep: Report,
                   root: str = ROOT) -> None:
    known = {c["prompt"] for c in iter_cases(corpus)}
    ups = load_upgrades(root)
    rep.stats["upgrades"] = len(ups)
    for uid, e in ups.items():
        host, pos = e.get("host"), e.get("positive", [])
        nms = [n["prompt"] if isinstance(n, dict) else n for n in e.get("near_miss", [])]
        if e.get("upgrade") != uid or host not in units:
            rep.add("U1-upgrade-shape", uid, f"`upgrade` must equal the file name and `host` "
                    f"({host!r}) name a shipped unit")
            continue
        if len(pos) < MIN_UPGRADE_CASES or len(nms) < MIN_UPGRADE_CASES:
            rep.add("U2-upgrade-counts", uid, f"{len(pos)} positives / {len(nms)} near-misses "
                    f"(need {MIN_UPGRADE_CASES} each)")
        for p in pos + nms:
            if p in known:
                rep.add("C4-duplicate", uid, f"prompt also in a unit corpus: {p!r}")
        for p in pos:
            r = model.rank(p, host)
            if r > POSITIVE_MAX_RANK or model.score(p, host) <= 0:
                top = ", ".join(f"{n}={s}" for n, s in model.ranking(p)[:3])
                rep.add("U3-upgrade-positive", uid, f"rank {r} for {p!r} (top: {top})")
        for p in nms:
            if model.ranking(p)[0][0] == host:
                rep.add("U4-upgrade-near-miss", uid, f"near-miss puts {host} first: {p!r}")


# ---------------------------------------------------------------------------------------------
# R1 (0.0.31) — the CLI corpus kind and the router's measured floors.
# ---------------------------------------------------------------------------------------------

def router_catalog(root: str = ROOT) -> dict:
    """The catalog built from `root`'s own sources (never the packaged copy)."""
    from pathlib import Path
    from mokata import catalog
    return catalog.build(root, pkg=Path(root) / "src" / "mokata")


def cli_units(cat: dict) -> Dict[str, Unit]:
    """The CLI corpus kind's units: routable catalog units with a CLI kind and no plugin twin."""
    from mokata.catalog import router_unit
    return {n: router_unit(u) for n, u in sorted(cat["units"].items())
            if u["routable"] and "cli" in u["kinds"] and not {"skill", "slash"} & set(u["kinds"])}


def router_model(cat: dict) -> Model:
    from mokata import catalog
    return catalog.router_model_from_units(cat["units"])


def lint_triggers(units: Dict[str, Unit], corpus: Dict[str, dict], rep: Report) -> None:
    for name, u in units.items():
        for trig in corpus.get(name, {}).get("triggers", []):
            if not phrase_present(trig, u.listing):
                rep.add("D5-trigger-removed", name,
                        f"corpus trigger {trig!r} is no longer in the help + engage text")


def check_cli_kind(root: str, rep: Report) -> None:
    from mokata.catalog import CatalogError
    try:
        cat = router_catalog(root)
    except CatalogError as exc:
        rep.add("H1-catalog", "catalog", str(exc))
        return
    units = cli_units(cat)
    corpus = load_corpus(root, CLI_CORPUS_DIR)
    model = router_model(cat)
    rep.stats["cli_units"] = len(units)
    rep.stats["cli_cases"] = sum(1 for _ in iter_cases(corpus))
    lint_triggers(units, corpus, rep)
    check_corpus(units, corpus, model, rep, corpus_dir=CLI_CORPUS_DIR,
                 known=[n for n, u in cat["units"].items() if u["routable"]])
    floors = load_floor(root)
    if floors is None:
        rep.notes.append(f"{FLOOR_FILE} not recorded yet: the router's floors are unchecked")
        return
    dev = grade(cat, **dev_sets(root, cat), floor=floors["floor"], margin=floors["margin"])
    rep.stats["router_dev"] = dev
    for k in ("top1", "top3", "confusion"):
        if dev[k] < floors["development"]["floors"][k]:
            rep.add("F1-dev-floor", k, f"development {k} {dev[k]} < recorded floor "
                    f"{floors['development']['floors'][k]}")
    if dev["false_hint"] > floors["development"]["false_hint_ceiling"]:
        rep.add("F1-dev-floor", "false_hint", f"development false-hint {dev['false_hint']} > "
                f"ceiling {floors['development']['false_hint_ceiling']}")


#: Floors sit this far below the measured rate (about one standard error at n ~ 180, p ~ 0.8)...
FLOOR_DROP = 0.03
#: ...and the false-hint ceiling this far above it.
CEILING_RISE = 0.02
#: D29: the RT-7 hint ships ON only when held-out false hints <= 5 % and precision >= 90 %.
HINT_FALSE_MAX = 0.05
HINT_PRECISION_MIN = 0.90
#: The development grid FLOOR/MARGIN are chosen on (never on held-out data). MARGIN starts at 1:
#: a tie between the top two is never a confident match (RT-9), whatever the data prefers.
FLOOR_GRID = (5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0)
MARGIN_GRID = (1.0, 2.0, 3.0, 4.0)
#: Development targets the chosen pair must meet with headroom under D29's held-out bar.
DEV_FALSE_MAX = 0.02
DEV_PRECISION_MIN = 0.95


def load_floor(root: str = ROOT) -> Optional[dict]:
    path = os.path.join(root, FLOOR_FILE)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def dev_sets(root: str, cat: dict) -> dict:
    """The builder's development data: both corpus kinds' positives and confusions, plus the
    builder's own off-topic prompts."""
    pos, conf = [], []
    for corpus in (load_corpus(root), load_corpus(root, CLI_CORPUS_DIR)):
        for c in iter_cases(corpus):
            if c["kind"] == "positive":
                pos.append({"unit": c["target"], "prompt": c["prompt"]})
            elif c["expect"]:
                conf.append({"prompt": c["prompt"], "correct": c["expect"], "rival": c["target"]})
    with open(os.path.join(root, DEV_OFFTOPIC_FILE), encoding="utf-8") as fh:
        off = [{"prompt": p} for p in json.load(fh)["off_topic"]]
    return {"positives": pos, "off_topic": off, "confusions": conf}


def grade(cat: dict, *, positives: Sequence[dict], off_topic: Sequence[dict],
          confusions: Sequence[dict], floor: float, margin: float, ctx=None) -> dict:
    """The router's rates on one data set. Names resolve through `catalog.resolve`. Only
    aggregates come back — never a prompt (the held-out set is graded by this function too).
      top1 / top3   positives whose unit ranks first / in the first three (no context);
      confusion     confusions whose correct unit outscores the rival;
      false_hint    off-topic prompts the router answers with `match`;
      precision     positives that fire (`match`) whose top candidate is the unit;
      fire          positives that fire at all.
    `ctx` is the hook's `RouteContext` for every prompt (None = words alone; R2: see
    `grade_in_context`, which grades the held-out set under every stage the hook can stamp)."""
    from mokata import catalog
    from mokata.skill_router import MATCH, route
    r = lambda n: catalog.resolve(n, cat) or n  # noqa: E731
    model = catalog.router_model(cat)
    t1 = t3 = fired = right = 0
    for c in positives:
        hit = catalog.hits(c["unit"], cat) or {c["unit"]}     # an entry's host is a hit (S0)
        ranked = [n for n, _s in model.ranking(c["prompt"])[:3]]
        t1 += bool(hit & set(ranked[:1]))
        t3 += bool(hit & set(ranked))
        a = route(c["prompt"], ctx, cat, floor=floor, margin=margin)
        if a.status == MATCH:
            fired += 1
            right += a.candidates[0]["name"] in hit
    fh = sum(route(c["prompt"], ctx, cat, floor=floor, margin=margin).status == MATCH
             for c in off_topic)
    # S0: a pair whose two sides now share a hit (`bug` vs `debug`, `frontend-perf` vs
    # `performance`) was MERGED — one skill answers both, so it is no longer a confusion to grade.
    hs = lambda n: catalog.hits(n, cat) or {r(n)}  # noqa: E731
    best = lambda p, units: max(model.score(p, u) for u in units)  # noqa: E731
    live = [c for c in confusions if not hs(c["correct"]) & hs(c["rival"])]
    cw = sum(best(c["prompt"], hs(c["correct"])) > best(c["prompt"], hs(c["rival"])) for c in live)
    q = lambda a, b: round(a / b, 4) if b else 0.0  # noqa: E731
    return {"top1": q(t1, len(positives)), "top3": q(t3, len(positives)),
            "confusion": q(cw, len(live)), "false_hint": q(fh, len(off_topic)),
            "precision": q(right, fired), "fire": q(fired, len(positives)),
            "n": {"positives": len(positives), "off_topic": len(off_topic),
                  "confusions": len(live)}}


def stages_of(cat: dict) -> List[str]:
    """Every stage the prompt hook can stamp: no stage, plus each stage any unit's `phase` signal
    names. Derived from the catalog, never typed, so a stage added to a signal is graded at once."""
    return [""] + sorted({p for u in cat["units"].values()
                          for p in (u.get("signals") or {}).get("phase", ())})


def wilson(k: int, n: int, z: float = 1.96) -> List[float]:
    """The Wilson score interval for k of n (95% by default)."""
    if not n:
        return [0.0, 0.0]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def heldout_sha(root: str = ROOT) -> str:
    import hashlib
    with open(os.path.join(root, HELDOUT_FILE), "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def grade_in_context(cat: dict, heldout: dict, *, floor: float, margin: float) -> dict:
    """H3R1-CUT-LOWS: the held-out set graded the way the live hook routes, once per stage. The
    number that counts is the WORST stage (the hook stamps whichever stage the run is in)."""
    from mokata.skill_router import RouteContext
    per = {}
    for st in stages_of(cat):
        g = grade(cat, positives=heldout["positives"], off_topic=heldout["off_topic"],
                  confusions=[], floor=floor, margin=margin, ctx=RouteContext(stage=st))
        fired = round(g["fire"] * g["n"]["positives"])
        right = round(g["precision"] * fired)
        per[st or "(none)"] = {"precision": g["precision"], "false_hint": g["false_hint"],
                               "fired": fired, "right": right}
    worst = min(per, key=lambda k: (per[k]["precision"], k))
    w = per[worst]
    return {"stages": per, "worst_stage": worst, "worst_precision": w["precision"],
            "interval": wilson(w["right"], w["fired"]), "n_fired": w["fired"],
            "worst_false_hint": max(v["false_hint"] for v in per.values()),
            "n": {"positives": len(heldout["positives"]), "off_topic": len(heldout["off_topic"])},
            "set_sha256": heldout_sha()}


def choose_floor_margin(cat: dict, sets: dict) -> Tuple[float, float, dict]:
    """FLOOR and MARGIN from the DEVELOPMENT grid: the pair with the most positives firing whose
    development false-hint rate <= DEV_FALSE_MAX and precision >= DEV_PRECISION_MIN (ties: the
    higher floor, then the higher margin). Falls back to the strictest pair when none qualifies."""
    best = None
    for f in FLOOR_GRID:
        for m in MARGIN_GRID:
            g = grade(cat, **sets, floor=f, margin=m)
            ok = g["false_hint"] <= DEV_FALSE_MAX and g["precision"] >= DEV_PRECISION_MIN
            key = (ok, g["fire"] if ok else 0.0, f, m)
            if best is None or key > best[0]:
                best = (key, f, m, g)
    return best[1], best[2], best[3]


def _floors(measured: dict, old: Optional[dict]) -> dict:
    """measured - FLOOR_DROP per rate, ratcheted: a re-record raises a floor, never lowers one."""
    out = {k: round(max(0.0, measured[k] - FLOOR_DROP), 4) for k in ("top1", "top3", "confusion")}
    ceiling = round(min(1.0, measured["false_hint"] + CEILING_RISE), 4)
    if old:
        out = {k: max(v, old["floors"].get(k, 0.0)) for k, v in out.items()}
        ceiling = min(ceiling, old.get("false_hint_ceiling", 1.0))
    return {"measured": measured, "floors": out, "false_hint_ceiling": ceiling}


def hint_clears(measured: dict, in_context: Optional[dict] = None) -> bool:
    """D29's bar, on the words-only grade AND (when given) the worst stage's grade."""
    ok = (measured["false_hint"] <= HINT_FALSE_MAX
          and measured["precision"] >= HINT_PRECISION_MIN)
    if in_context is not None:
        ok = (ok and in_context["worst_false_hint"] <= HINT_FALSE_MAX
              and in_context["worst_precision"] >= HINT_PRECISION_MIN)
    return ok


def listing_now(root: str = ROOT) -> dict:
    """RT-4: the always-loaded (model-invocable) listing: its units and its characters."""
    cat = router_catalog(root)
    units = load_units(root)
    inv = sorted(n for n, u in cat["units"].items() if u["model_invocable"])
    return {"chars": sum(len(n) + len(units[n].listing) for n in inv), "units": inv}


def record(root: str = ROOT, heldout: Optional[dict] = None) -> dict:
    """Grade development and held-out data ONCE and write FLOOR_FILE (aggregates only)."""
    import gzip
    cat = router_catalog(root)
    sets = dev_sets(root, cat)
    old = load_floor(root)
    if old:
        floor, margin = old["floor"], old["margin"]
        dev = grade(cat, **sets, floor=floor, margin=margin)
    else:
        floor, margin, dev = choose_floor_margin(cat, sets)
    if heldout is None:
        with gzip.open(os.path.join(root, HELDOUT_FILE), "rt", encoding="utf-8") as fh:
            heldout = json.load(fh)
    held = grade(cat, positives=heldout["positives"], off_topic=heldout["off_topic"],
                 confusions=heldout["confusions"], floor=floor, margin=margin)
    held_ctx = grade_in_context(cat, heldout, floor=floor, margin=margin)
    data = {
        "chosen_on": "development", "floor": floor, "margin": margin,
        "development": _floors(dev, (old or {}).get("development")),
        "heldout": _floors(held, (old or {}).get("heldout")),
        "hint": {"false_hint_max": HINT_FALSE_MAX, "precision_min": HINT_PRECISION_MIN,
                 "clears": hint_clears(held, held_ctx)},
        "heldout_context": held_ctx,
        "listing": (old or {}).get("listing") or listing_now(root),
    }
    write_json(os.path.join(root, FLOOR_FILE), data)
    return data


# ---------------------------------------------------------------------------------------------
# `claude plugin eval` suite generation (the live tier's input; never run in CI).
# ---------------------------------------------------------------------------------------------

#: Keys `claude plugin eval` accepts in prompt.md frontmatter (an unknown key is an error).
PROMPT_KEYS = frozenset({"schema_version", "name", "description", "tags", "plugins", "runs",
                         "expected_outcome", "model", "max_turns", "timeout_seconds",
                         "allowed_tools", "append_system_prompt", "env"})
GRADER_KEYS = frozenset({"type", "weight", "arm", "tool", "input_match", "min", "max"})


def _yaml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)        # a JSON string is a valid YAML scalar


def case_dir_name(case: dict, index: int) -> str:
    return f"{case['target']}--{'pos' if case['kind'] == 'positive' else 'nm'}-{index:02d}"


def generate_plugin_eval(corpus: Dict[str, dict], out_dir: str, plugin: str = "mokata",
                         runs: int = 3) -> List[str]:
    """Write one `claude plugin eval` case per corpus prompt; return the case directories.

    A positive is graded by `tool_used: Skill` matching the unit (min 1); a near-miss by the same
    grader with min 0 / max 0 and `arm: both`, the documented "must not invoke" shape. The suite is
    meant for `--ablation none` (no no-plugin arm: a trigger check has no baseline)."""
    written = []
    counters: Dict[Tuple[str, str], int] = {}
    for case in iter_cases(corpus):
        key = (case["target"], case["kind"])
        counters[key] = counters.get(key, 0) + 1
        name = case_dir_name(case, counters[key])
        d = os.path.join(out_dir, name)
        os.makedirs(os.path.join(d, "graders"), exist_ok=True)
        tags = ["skill-trigger", case["target"], case["kind"]]
        front = [
            "---",
            f"name: {name}",
            f"description: {_yaml_str(case['kind'] + ' for ' + case['target'])}",
            f"tags: [{', '.join(tags)}]",
            f"runs: {runs}",
            "max_turns: 3",
            "timeout_seconds: 180",
            "allowed_tools: [Skill]",
            "---",
            "",
        ]
        with open(os.path.join(d, "prompt.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(front) + case["prompt"] + "\n")
        # Unit names are [a-z0-9-] (checked), so they go in unescaped: `re.escape` would emit `\-`,
        # which a JavaScript regex compiled with the `u` flag rejects.
        if not UNIT_NAME.match(case["target"]):
            raise ValueError(f"unit name {case['target']!r} is not [a-z0-9-]")
        match = "'\"skill\"\\s*:\\s*\"(?:" + plugin + ":)?" + case["target"] + "\"'"
        if case["kind"] == "positive":
            grader = ["---", "type: tool_used", "tool: Skill", f"input_match: {match}", "min: 1",
                      "---", "", f"The {case['target']} skill fired."]
        else:
            grader = ["---", "type: tool_used", "tool: Skill", f"input_match: {match}", "min: 0",
                      "max: 0", "arm: both", "---", "",
                      f"The {case['target']} skill did NOT fire (near-miss)."]
        with open(os.path.join(d, "graders", "trigger.md"), "w", encoding="utf-8",
                  newline="\n") as fh:
            fh.write("\n".join(grader) + "\n")
        written.append(d)
    return written


# ---------------------------------------------------------------------------------------------
# CLI.
# ---------------------------------------------------------------------------------------------

def _print_report(rep: Report, as_json: bool) -> None:
    if as_json:
        print(json.dumps({"ok": rep.ok, "stats": rep.stats, "notes": rep.notes,
                          "findings": [asdict(f) for f in rep.findings]}, indent=1))
        return
    for f in rep.findings:
        print(f.line())
    for n in rep.notes:
        print("note: " + n)
    s = rep.stats
    print(f"skill-evals gate: {s.get('units')} units, {s.get('cases')} cases, "
          f"max overlap {s.get('overlap_max')}, replay source={s.get('replay_source')} "
          f"({s.get('replay_decisions')} decisions, pass-rate {s.get('replay_pass_rate')}), "
          f"lexical top-1: positives {s.get('lexical_positive_top1')}, near-misses not-top-1 "
          f"{s.get('lexical_near_miss_not_top1')} -> "
          + ("GREEN" if rep.ok else f"RED ({len(rep.findings)} finding(s))"))


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=ROOT)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gate", help="the deterministic CI gate (exit 1 on any finding)")
    g.add_argument("--json", action="store_true")
    e = sub.add_parser("explain", help="rank every unit for one prompt under the lexical model")
    e.add_argument("prompt")
    sub.add_parser("overlap", help="the ten most-overlapping unit pairs")
    sub.add_parser("seed-replay", help="(re)write the replay fixtures from the corpus "
                   "expectations, labelled source=seed")
    ro = sub.add_parser("route", help="the router: --record grades development + held-out data "
                        "once and writes router_floor.json (aggregates only)")
    ro.add_argument("--record", action="store_true")
    gen = sub.add_parser("generate-plugin-eval", help="write a `claude plugin eval` suite")
    gen.add_argument("out_dir")
    gen.add_argument("--runs", type=int, default=3)
    args = ap.parse_args(argv)

    if args.cmd == "gate":
        rep = gate(args.root)
        _print_report(rep, args.json)
        return 0 if rep.ok else 1
    if args.cmd == "seed-replay":
        data = seed_replay(args.root)
        write_json(os.path.join(args.root, REPLAY_FILE), data)
        print(f"wrote {len(data['decisions'])} seed decision(s) to {REPLAY_FILE}")
        return 0
    if args.cmd == "route":
        if not args.record:
            print(json.dumps(load_floor(args.root), indent=1))
            return 0
        data = record(args.root)
        print(json.dumps({k: data[k] for k in ("floor", "margin", "chosen_on", "hint")}, indent=1))
        for kind in ("development", "heldout"):
            print(kind, json.dumps(data[kind]["measured"]))
        return 0
    units = load_units(args.root)
    model = Model(units)
    if args.cmd == "explain":
        for name, score in model.ranking(args.prompt)[:8]:
            print(f"{score:8.3f}  {name}")
        return 0
    if args.cmd == "overlap":
        for ov, a, b in model.overlaps()[:10]:
            print(f"{ov:.4f}  {a} ~ {b}")
        return 0
    if args.cmd == "generate-plugin-eval":
        n = len(generate_plugin_eval(load_corpus(args.root), args.out_dir, runs=args.runs))
        print(f"wrote {n} case(s) under {args.out_dir}")
        return 0
    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
