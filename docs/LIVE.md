# Live measurement (part 2, not run yet)

Nothing in this file has been run. It is the plan for the live run through the Claude Code CLI;
results will be added to docs/RESULTS.md as new rows with their raw files under results/.

Budget: the cap in docs/RESULTS.md ("Live-call budget") covers every call below: both target runs,
the calibration set and the judge calls on the second run. All commands share one counter file,
so the provider refuses the call after the cap, and retries count toward it.

```bash
L=results/20261216-live            # one dir for the shared counter and the recordings
C="--calls $L/calls.jsonl --budget 60 --record $L/recordings"

# 1. prompt v1 and prompt v2 of the toy agent, one CLI call per case
aeh run evals/support.yaml --provider claude-cli --prompt-version v1 --run-id live-v1 --out $L $C
aeh run evals/support.yaml --provider claude-cli --prompt-version v2 --run-id live-v2 --out $L $C

# 2. judge calibration: labelled answers, one judge call each
aeh calibrate evals/judge_calibration.yaml --judge-provider claude-cli --out $L/calibration $C

# 3. judge the v2 answers with the calls that are left (the cap stops it; listed ids first)
aeh grade $L/live-v2 --suite evals/support.yaml --judge-provider claude-cli --only <ids> $C

# 4. report, diff and gate (no calls)
aeh report $L/live-v2 --baseline $L/live-v1 --suite evals/support.yaml
aeh gate $L/live-v1 $L/live-v2 --suite evals/support.yaml
```

A run stopped by the cap exits with code 1 and keeps its finished rows; `--resume` continues it
after the budget is raised. The recordings let `--provider replay --recordings $L/recordings`
repeat every answer offline afterwards.
