# agent-eval-harness - test an LLM agent like software: YAML cases, graders, one HTML report, a CI gate

![demo](docs/demo.svg)

## What it does
Teams that change an agent's prompt or model cannot tell whether answers got better or worse
until a customer notices. Write the cases once in YAML (input, required facts, forbidden phrases,
format rules, a rubric); the harness runs them against the agent, grades each answer with rules,
an LLM judge and an optional human review, and writes one HTML report with pass rate, cost and
latency. A gate command compares two runs and fails CI when quality drops or a case went missing.

## Architecture
```mermaid
flowchart LR
  Y[cases.yaml] --> R[runner: fresh session per case, timeout, resume]
  R --> T[target adapter: command / python / http]
  T --> P[provider: fake / replay / claude-cli / anthropic / openai]
  R --> G1[rule graders: contains, forbid, regex, max_lines, json_schema]
  R --> G2[LLM judge: rubric to JSON verdict, prompt judge-v1]
  R --> G3[human queue: CSV out, verdicts in]
  G1 & G2 & G3 --> S[results.jsonl + envelopes.jsonl]
  S --> H[HTML report: pass rate, cost, latency]
  S --> D[diff vs baseline] --> X[gate: exit code]
```
The target is the agent under test; the provider is the model it calls (the toy agent in
examples/support_agent/ takes the provider as an argument). The LLM is used in two places only:
inside the agent under test and as the judge. Rules, the human queue, diff, gate and report are
plain code with no model call, and the default provider is a scripted fake, so everything here
runs offline.

## Key decisions
| Decision | Options considered | Why this one | Trade-off |
|---|---|---|---|
| A missing case counts as not passed and fails the gate | pass rate over the rows that exist; a warning | a run that skips a failing case would otherwise look better | a run stopped by the call cap cannot pass until it is resumed |
| The judge must reply with exactly one JSON object; anything else is a judge error, never a pass | search the reply for "pass"; retry until it parses | a loose parser turns a rambling reply into a pass | a judge that wraps its JSON in prose costs a case until its prompt is fixed (a json code fence is accepted) |
| Status order: target error, then rules, then human, then judge | judge first; an average of scores | rules are deterministic facts; a reviewer may overrule the judge, not a forbidden phrase | a correct answer with a forbidden word fails even if the judge likes it |
| Anthropic and OpenAI adapters speak the documented REST shape over httpx | the vendor SDKs | one small optional dependency; respx mocks exactly what goes over the wire | no SDK retries or streaming |
| Scripted fake provider in the claude CLI envelope shape, per prompt version | an echo fake; live calls in tests | report, diff and gate run offline and reproduce byte for byte | offline pass rates say nothing about any model |
| One HTML file from a jinja2 template with autoescape, no JavaScript | a chart library; JSON plus a viewer | opens anywhere, can be attached to a CI run, answers cannot inject markup | no sorting or filtering in the page |

Longer notes: [docs/DECISIONS.md](docs/DECISIONS.md).

## How quality is checked
- Tests: unit, contract (claude CLI fake built from captured shapes, API adapters with mocked HTTP, HTTP target against a local stub server) and hypothesis property tests, run with `pytest`; 198 tests passed [R1]
- Bad samples (tests/bad_samples/): an answer with the required fact and a forbidden phrase must fail (tests/unit/test_rules.py); a judge reply that is not JSON must be a judge error, never a pass (tests/unit/test_judge.py); a run with a missing case must fail the gate although its own rows look better (tests/unit/test_gate.py)
- Properties (hypothesis): no grader raises on any text or any JSON value; the judge parser returns pass only for an explicit pass object
- Pinned output: the demo report must equal docs/report-demo.html byte for byte, also under different hash seeds; every docs/RESULTS.md row must equal the value of its raw file
- Eval: evals/support.yaml (synthetic support-desk cases) on the toy agent with the scripted fake provider, offline: prompt v2 passes 18/20 [R2], prompt v1 passes 4/20 [R3]. These are fake answers written to exercise the harness, not a model measurement
- Gate on the demo runs: equal runs exit 0 [R4], the quality drop exits 1 [R5], a missing case exits 1 [R6]
- Cost and latency: no live run yet; the fake reports zero cost and a latency formula
- CI: GitHub Actions, lint + tests, offline, no secrets

## Failure modes and limits
- Nothing here ran live. Part two (the live run through the Claude Code CLI on the toy agent, two prompt versions plus judge calls, inside the cap in docs/RESULTS.md) is not done; its commands are in [docs/LIVE.md](docs/LIVE.md). Every number above comes from offline runs with the scripted fake provider.
- The offline pass rates are scripted: the fake answers each case per prompt version from examples/support_agent/fake_script.yaml, and the fake judge from fake_judge.yaml. They show that grading, report, diff and gate work, not how good any prompt or model is. The suite is small (twenty cases, twelve labelled judge answers), so even a live pass rate would move by whole cases.
- Judge agreement with the labels in evals/judge_calibration.yaml is **not measured yet** (part two). The judge prompt is versioned (`judge-v1`); a new prompt needs a new calibration run.
- claude-cli provider: never called from this repo. Its fixtures are synthetic, with the key structure of two live envelopes captured on this host (a successful call and an authentication failure) and invented values. Multi-turn and multi-model envelopes were not seen. The adapter replaces the CLI's default system prompt with `--system-prompt`; that flag is taken from the CLI help text and was **not seen live** (the preflight in docs/LIVE.md is its first live use). The system text (toy prompt with its policy, or the judge instruction) goes on the command line, so it is visible in the process list; the user prompt goes on stdin. The cost is an API-equivalent figure reported by the Claude Code CLI; under a subscription `total_cost_usd` is not money paid.
- Live-call safety is tested offline only (a fake CLI runner): a command stops at the cap, on an error envelope, when the binary cannot start, or after three provider errors in a row, and leaves the cases it did not reach missing; real exit codes and timing of the CLI were not seen. Envelopes and recordings are stored with `session_id` and `uuid` replaced by fixed placeholders.
- Anthropic and OpenAI adapters: mocked only, never run against the live API. Request and response shapes come from the official reference pages (Messages create, Chat Completions create) read on 2026-12-16; the error body shape, the `anthropic-version` header value and Bearer auth are **not verified** against a live reply. Error rows keep the HTTP status and error type only, not the server message. They report no cost.
- Case files are trusted input: a regex that repeats a group holding a repeat is refused when the file is read, but other slow patterns are not detected and a regex check has no time limit.
- Latency: the provider's own duration when it reports one, else wall time; the fake's duration is a formula of the answer length. A python target that times out cannot be killed and keeps running in the background; use the command target for agents that may hang.
- The HTTP target was tested only against a local stub server. `json_schema` checks support a small subset (type, required, properties, items, enum).
- The HTML report was checked as text by tests (no script, no external resource, escaped answers, totals); it was not reviewed in a browser.
- CI: the workflow was run only as its steps on this host; the pinned action SHAs and a real GitHub runner were **not checked**.

## Run it
`pip install -e . && python -m agent_eval_harness demo` (offline, from the repo root: runs prompt v1 and v2 with the fake provider, writes results/tmp/demo/report.html, runs the gate both ways); one suite: `aeh run evals/support.yaml --script examples/support_agent/fake_script.yaml --prompt-version v2`, then `aeh report results/<run-id>`. Live, optional, counts toward the cap: see docs/LIVE.md.

## Stack
- pydantic - case, check and calibration schemas with readable errors
- PyYAML - case files
- jinja2 - the single-file HTML report (autoescape)
- httpx - optional extras `anthropic` / `openai` only (the two API adapters)
- pytest, pytest-socket, hypothesis, respx, ruff - dev only (offline tests by force, property tests, HTTP mocks, lint and format)

## How this was built
Designed and reviewed by Yaroslav Kostyk; code written with Claude Code agents under review (see commit trailers).

## License
MIT
