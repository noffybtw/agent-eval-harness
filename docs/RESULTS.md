# Results
Every number in README.md comes from a row below. Raw output of each run is in results/<run-id>/.

| ID | Metric | Value | Unit | Command | Date (UTC) | Environment | Commit | Raw |
|----|--------|-------|------|---------|------------|-------------|--------|-----|
| R1 | tests passed | 198 | tests | `pytest -p no:cacheprovider` | 2026-12-16 | E1 | 841f250 | results/20261216-tests/pytest.txt |
| R2 | offline demo pass rate, prompt v2, scripted fake provider and fake judge (not a model measurement) | 18/20 | cases | `python -m agent_eval_harness demo --out results/20261216-demo` | 2026-12-16 | E1 | 841f250 | results/20261216-demo/demo-v2/results.jsonl |
| R3 | offline demo pass rate, prompt v1, scripted fake provider and fake judge (not a model measurement) | 4/20 | cases | `python -m agent_eval_harness demo --out results/20261216-demo` | 2026-12-16 | E1 | 841f250 | results/20261216-demo/demo-v1/results.jsonl |
| R4 | gate exit code, demo v2 against itself | 0 | exit code | `aeh gate results/20261216-demo/demo-v2 results/20261216-demo/demo-v2 --suite evals/support.yaml` | 2026-12-16 | E1 | 841f250 | results/20261216-demo/gate-same.txt |
| R5 | gate exit code, demo v1 candidate against v2 baseline (quality drop) | 1 | exit code | `aeh gate results/20261216-demo/demo-v2 results/20261216-demo/demo-v1 --suite evals/support.yaml` | 2026-12-16 | E1 | 841f250 | results/20261216-demo/gate-drop.txt |
| R6 | gate exit code, candidate with a missing case (bad sample) | 1 | exit code | `aeh gate tests/bad_samples/gate_missing_case/baseline.jsonl tests/bad_samples/gate_missing_case/candidate.jsonl` | 2026-12-16 | E1 | 841f250 | results/20261216-gate/missing-case.txt |

## Environments
E1: Linux x86_64, 6 vCPU, 11 GB RAM, Python 3.12.3, deps from requirements.lock; no LLM call, no network (fake provider only)

## Live-call budget
Cap for this repo: 60 calls. Used: 0 (run ids: none; the live run is part 2, see docs/LIVE.md). Provider: `claude -p --model claude-sonnet-5-5 --output-format json`, subscription.
Calls that failed or were retried count toward the cap.
