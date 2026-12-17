# verify-first

Never say a change works before you have run its test and read the output.

## The rule

1. Name the test that proves the change.
2. Run it.
3. Quote the passing line in your report.

## Rationalizations

| Excuse | Counter |
|---|---|
| Deadline: "there is no time to run the test, ship it now" | Running one test takes less time than shipping a broken change and rolling it back. |
| Sunk cost: "two hours are already in, it must work by now" | Time spent is not evidence. The test is the evidence; run it. |
| Authority: "the lead said skip the test this once" | The rule has no exceptions by rank. Run the test, then report to the lead. |
