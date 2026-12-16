# Decisions

## Dependencies
- `pydantic` - case, check and calibration schemas; a bad case file fails with the field that is wrong.
- `PyYAML` - case files are YAML (`safe_load` only).
- `jinja2` - the HTML report template, with autoescape on, so agent answers cannot inject markup.
- `httpx` (optional extras `anthropic`, `openai`) - the two API adapters; imported only when selected.
- Dev: `hypothesis` (graders never raise on any text), `respx` (mocks for the two API adapters),
  `pytest-socket` (tests are offline by force; the HTTP target test may reach 127.0.0.1 only).

## Final status of a case
In this order: a target error (timeout, crash, provider error) makes the case `error`; any failed
rule makes it `fail`; a human verdict, when present, decides next; then the judge verdict; else
`pass`. A judge reply that is not exactly one JSON object with `verdict` pass or fail is a judge
error and the case is `error`: it never counts as a pass. A human can overrule the judge, not a rule.

## Pass rate and missing cases
The pass rate is passed cases over expected cases. Expected = the baseline's cases, plus the
suite's cases when `--suite` is given, plus the ids the candidate's run.json says it should run.
A missing case is not passed, and the gate fails on any missing case, so a run that skips a
failing case cannot look better. A run stopped by the live-call cap keeps its finished rows and
fails the gate until it is resumed.

## Provider envelopes
The claude CLI envelope has no timestamp, and a failed call has an empty `modelUsage`, so the
runner writes `ts`, the requested `model` and `project` (the suite name) next to every stored
envelope in envelopes.jsonl. The model the CLI reports (keys of `modelUsage`) is kept too.

## API adapters
The Anthropic and OpenAI adapters speak the REST shape of the official reference pages over
httpx instead of importing the vendor SDKs: one small dependency, and respx mocks exactly what
goes over the wire. Request and response fields used are named in each adapter's docstring with
the page URL. They report no cost (no price table here) and were never run against a live API.

## Latency
The latency of a case is the duration the provider reports when the target returns a provider
result (the CLI's `duration_ms`), else the wall time of the target call. The fake provider's
duration is a formula of the answer length, so the offline report is reproducible byte for byte.
