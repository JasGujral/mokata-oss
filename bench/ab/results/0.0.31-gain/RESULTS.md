# mokata A/B benchmark — results

- agent: claude-code 2.1.311, headless, --permission-mode bypassPermissions (Jas, 2026-12-16) (None)
- mokata: None · corpus sha256 `None`
- tasks: None · repeats per task per arm: 3 · date: 2026-12-16
- rows: 195 · contaminated (excluded): 0
- **publishable: NO** — a claim needs a live Claude Code run, ≥5 repeats and zero contaminated rows

| task | arm | n | solve rate | median score | median turns | median tokens |
|---|---|---|---|---|---|---|
| SK-1-1 | mokata | 3 | 100% | 1.0 | 3.0 | 86260.0 |
| SK-1-2 | mokata | 3 | 100% | 1.0 | 3.0 | 86547.0 |
| SK-1-3 | mokata | 3 | 100% | 1.0 | 4.0 | 115993.0 |
| SK-2-1 | mokata | 3 | 100% | 1.0 | 4.0 | 116034.0 |
| SK-2-2 | mokata | 3 | 100% | 1.0 | 5.0 | 145064.0 |
| SK-2-3 | mokata | 3 | 0% | 0.0 | 4.0 | 117119.0 |
| SK-3-1 | mokata | 3 | 100% | 1.0 | 7.0 | 209053.0 |
| SK-3-2 | mokata | 3 | 100% | 1.0 | 6.0 | 179995.0 |
| SK-3-3 | mokata | 3 | 100% | 1.0 | 6.0 | 179319.0 |
| SK-4-1 | mokata | 3 | 100% | 1.0 | 6.0 | 177341.0 |
| SK-4-2 | mokata | 3 | 100% | 1.0 | 7.0 | 209435.0 |
| SK-4-3 | mokata | 3 | 100% | 1.0 | 6.0 | 179359.0 |
| SK-5-1 | mokata | 3 | 67% | 1.0 | 6.0 | 185961.0 |
| SK-5-2 | mokata | 3 | 67% | 1.0 | 6.0 | 176998.0 |
| SK-5-3 | mokata | 3 | 0% | 0.5 | 4.0 | 117315.0 |
| SK-6-1 | mokata | 3 | 100% | 1.0 | 4.0 | 118414.0 |
| SK-6-2 | mokata | 3 | 100% | 1.0 | 4.0 | 117056.0 |
| SK-6-3 | mokata | 3 | 100% | 1.0 | 5.0 | 150835.0 |
| SK-7-1 | mokata | 3 | 100% | 1.0 | 4.0 | 118601.0 |
| SK-7-2 | mokata | 3 | 100% | 1.0 | 6.0 | 179100.0 |
| SK-7-3 | mokata | 3 | 100% | 1.0 | 4.0 | 118409.0 |
| SK-8-1 | mokata | 3 | 100% | 1.0 | 4.0 | 116763.0 |
| SK-8-2 | mokata | 3 | 100% | 1.0 | 5.0 | 147640.0 |
| SK-8-3 | mokata | 3 | 100% | 1.0 | 6.0 | 174922.0 |
| SX-5-1 | mokata | 3 | 100% | 1.0 | 5.0 | 144903.0 |
| U-change-form-1 | mokata | 3 | 100% | 1.0 | 4.0 | 119870.0 |
| U-exec-status-1 | mokata | 3 | 100% | 1.0 | 18.0 | 481007.0 |
| U-non-goals-1 | mokata | 3 | 67% | 1.0 | 7.0 | 241444.0 |
| U-not-verified-1 | mokata | 3 | 100% | 1.0 | 7.0 | 212908.0 |
| U-onboard-map-1 | mokata | 3 | 100% | 1.0 | 12.0 | 519266.0 |
| U-pressure-test-1 | mokata | 3 | 33% | 0.6667 | 9.0 | 298798.0 |
| U-trace-back-1 | mokata | 3 | 100% | 1.0 | 5.0 | 161501.0 |
| U-verify-red-1 | mokata | 3 | 0% | 0.5 | 4.0 | 117681.0 |

## Overall

- **mokata**: solve rate 86% · median task score 1.0 · median tokens 148927.0

Scored by the hidden test suites' recorded outcomes (`python -m unittest`), never by a model. Raw rows: `raw.jsonl`; re-derive with `python -m bench.ab summarize --raw raw.jsonl`.
