# Live measurement (part two, run on 2026-12-16)

The plan below was run once on 2026-12-16 (04:09 to 04:14 UTC), as written, from a fresh clone
of commit 90aaad0: 57 calls of the cap of 60, no retry, no stop, every command exited 0. The
results are rows R7 to R16 of docs/RESULTS.md (environment E2); the raw files, the command log
(run-log.txt), the rules-only gate output and the recordings are in results/20261216-live/.
The stored files were masked after the run with `aeh scrub results/20261216-live`: the CLI
passed the account's login e-mail to the model, two v1 answers quoted it, and every e-mail
address in those files is now `<email>` (nine files; nothing else changed, no status changed).
The plan text below is kept as it was before the run.

## Budget plan
The cap in docs/RESULTS.md ("Live-call budget") covers every call below. All commands share one
counter file, so the provider refuses the call after the cap; retries count toward it.

| Step | Calls |
|---|---|
| preflight (one call, fixed tiny prompt, first live use of `--system-prompt`) | 1 |
| prompt v1, one call per suite case | 20 |
| prompt v2, one call per suite case | 20 |
| judge calibration, one call per labelled answer | 12 |
| judge on four v2 answers (ids below) | 4 |
| planned | 57 |
| spare for retries | 3 |

One aeh process at a time on a counter file: run the commands one after another, never two in
parallel on the same `calls.jsonl` (the counter also takes a file lock).

## Judged ids (fixed before any live answer exists)
Rule: the first four cases of evals/support.yaml in suite order whose grading needs the judge.
Every case of that suite has a rubric (its own or the suite default), so these are the first
four suite ids: `return-window`, `refund-timing`, `shipping-standard`, `free-shipping`.
An unknown id in `--only` stops the command with exit code 2 before any call.

## Commands
```bash
L=results/20261216-live            # one dir for the shared counter and the recordings
C="--calls $L/calls.jsonl --budget 60 --record $L/recordings"

# 0. one counted call; go on only if it exits 0
aeh preflight --provider claude-cli --budget-file $L/calls.jsonl --budget 60 --record $L/recordings

# 1. prompt v1 and prompt v2 of the toy agent, one CLI call per case
aeh run evals/support.yaml --provider claude-cli --prompt-version v1 --run-id live-v1 --out $L --timeout 400 $C
aeh run evals/support.yaml --provider claude-cli --prompt-version v2 --run-id live-v2 --out $L --timeout 400 $C

# 2. the v1/v2 gate on rules-only rows (no calls), before any judge verdict exists
aeh gate $L/live-v1 $L/live-v2 --suite evals/support.yaml --rules-only

# 3. judge calibration: labelled answers, one judge call each
aeh calibrate evals/judge_calibration.yaml --judge-provider claude-cli --out $L/calibration $C

# 4. judge the four fixed v2 answers
aeh grade $L/live-v2 --suite evals/support.yaml --judge-provider claude-cli --only return-window,refund-timing,shipping-standard,free-shipping $C

# 5. report (no calls)
aeh report $L/live-v2 --baseline $L/live-v1 --suite evals/support.yaml
```

## Results rows
The v1 and v2 pass rates and the gate exit code come from the rules-only rows (step 2, or
`--rules-only` later). The four judged rows are a separate RESULTS line (judge verdicts on four
cases), and the calibration agreement is its own line; neither changes the v1/v2 comparison.

## When a command stops
A command that stops exits with code 1 and writes no `error` row for the cases it did not reach:
the cap is reached, the CLI returned an error envelope (for example logged out), the `claude`
binary cannot start (that call is refunded in the counter), or three provider errors came in a
row. Fix the cause, then rerun the same command: `aeh run ... --resume` continues a run,
`aeh run ... --retry-errors` also runs the cases with a target error again under the same run id
(finished rows stay), and `aeh grade` / `aeh calibrate` keep every verdict already paid for. A
resumed run must use the same prompt version, provider and model.

The recordings let `--provider replay --recordings $L/recordings` repeat every answer offline
afterwards. Envelopes and recordings are written with `session_id` and `uuid` replaced by fixed
placeholders, so they can be committed.
