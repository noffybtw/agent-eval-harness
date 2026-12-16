"""Command line: `aeh run | grade | report | diff | gate | human | calibrate | demo`.

Exit codes: 0 done (diff: no change for the worse; gate: passed), 1 quality gate failed, diff
found a regression or a missing case, or a run stopped at the live-call cap, 2 bad input.
`python -m agent_eval_harness demo` runs everything offline with the scripted fake provider.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections.abc import Callable
from pathlib import Path

from .cases import CaseFileError, TargetSpec, load_calibration, load_suite
from .diff import diff_runs, render_text
from .gate import gate
from .graders.human import HumanQueueError, export_queue, import_verdicts
from .graders.judge import calibrate
from .providers import PROVIDERS, Provider, ProviderError, Recorder, get_provider
from .report import write_report
from .results import ResultsError, raw_value, totals
from .runner import RunError, grade_run, run_suite
from .targets import make_target


def _provider_factory(args: argparse.Namespace, prefix: str, calls: Path) -> Callable[[], Provider]:
    name = getattr(args, f"{prefix}provider")
    model = getattr(args, f"{prefix}model")
    script = getattr(args, f"{prefix}script")
    record = getattr(args, "record", None)

    def make() -> Provider:
        p = get_provider(
            name,
            model=model,
            calls_file=calls,
            cap=args.budget,
            recordings=args.recordings,
            script=script,
        )
        return Recorder(p, record) if record else p

    make()  # fail early on a bad provider setup, before any case runs
    return make


def _add_provider_args(p: argparse.ArgumentParser, prefix: str, default: str | None) -> None:
    flag = prefix.replace("_", "-")
    p.add_argument(
        f"--{flag}provider", dest=f"{prefix}provider", default=default, choices=PROVIDERS
    )
    p.add_argument(f"--{flag}model", dest=f"{prefix}model", default=None)
    p.add_argument(
        f"--{flag}script",
        dest=f"{prefix}script",
        type=Path,
        default=None,
        help="fake provider: YAML file of scripted replies",
    )


def _add_budget_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--budget",
        type=int,
        default=0,
        help="live-call cap shared by target and judge calls (default 0: no live call)",
    )
    p.add_argument(
        "--calls", type=Path, default=None, help="call counter file (default RUN/calls.jsonl)"
    )
    p.add_argument("--recordings", type=Path, default=None, help="replay provider: recordings dir")
    p.add_argument(
        "--record", type=Path, default=None, help="save raw envelopes for a later replay"
    )


def cmd_run(args: argparse.Namespace) -> int:
    suite = load_suite(args.suite)
    spec = suite.target
    if spec is None:
        raise CaseFileError("the suite has no target")
    if args.prompt_version and spec.kind == "python":
        spec = TargetSpec.model_validate(
            {**spec.model_dump(), "kwargs": {**spec.kwargs, "prompt_version": args.prompt_version}}
        )
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = args.run_id or f"{stamp}-{args.provider}"
    run_dir = args.out / run_id
    calls = args.calls or run_dir / "calls.jsonl"
    factory = _provider_factory(args, "", calls)
    judge = _provider_factory(args, "judge_", calls)() if args.judge_provider else None
    summary = run_suite(
        suite,
        make_target(spec, args.suite.parent),
        factory,
        run_dir,
        run_id=run_id,
        provider_name=args.provider,
        model=factory().model,
        prompt_version=args.prompt_version,
        timeout_s=args.timeout,
        resume=args.resume,
        judge_provider=judge,
    )
    print(f"run {run_id}: {summary.ran} case(s) run, {summary.skipped} resumed")
    print(f"results written to {run_dir / 'results.jsonl'}")
    if summary.stopped:
        print("stopped: live-call cap reached; rerun with --resume after raising --budget")
        return 1
    return 0


def cmd_grade(args: argparse.Namespace) -> int:
    suite = load_suite(args.suite)
    calls = args.calls or args.run / "calls.jsonl"
    judge = _provider_factory(args, "judge_", calls)() if args.judge_provider else None
    only = set(args.only.split(",")) if args.only else None
    rows = grade_run(args.run, suite, judge, only=only)
    t = totals(rows)
    print(f"graded {t.cases} case(s): {t.passed} pass, {t.failed} fail, {t.errors} error")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    ids = load_suite(args.suite).ids() if args.suite else None
    out = write_report(args.run, args.out or args.run / "report.html", args.baseline, ids)
    print(f"report written to {out}")
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    ids = load_suite(args.suite).ids() if args.suite else None
    d = diff_runs(args.baseline, args.candidate, ids)
    print(render_text(d))
    return 1 if d.regressions or d.missing else 0


def cmd_gate(args: argparse.Namespace) -> int:
    ids = load_suite(args.suite).ids() if args.suite else None
    d = diff_runs(args.baseline, args.candidate, ids)
    g = gate(d, args.max_drop, args.min_pass_rate, args.no_regressions)
    print(render_text(d))
    print("gate: PASS" if g.ok else "gate: FAIL")
    for reason in g.reasons:
        print(f"  {reason}")
    return g.exit_code


def cmd_human(args: argparse.Namespace) -> int:
    if args.action == "export":
        n = export_queue(args.run, args.file, args.flagged)
        print(f"{n} case(s) exported to {args.file}")
    else:
        n = import_verdicts(args.run, args.file)
        print(f"{n} human verdict(s) imported into {args.run / 'results.jsonl'}")
    return 0


def cmd_calibrate(args: argparse.Namespace) -> int:
    cal = load_calibration(args.file)
    args.out.mkdir(parents=True, exist_ok=True)
    judge = _provider_factory(args, "judge_", args.calls or args.out / "calls.jsonl")()
    res = calibrate(judge, cal.items)
    out = args.out / "calibration.jsonl"
    out.write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in res.rows), encoding="utf-8"
    )
    print(
        f"judge agreement with labels: {res.agreed}/{res.total}, judge errors: {res.judge_errors}"
    )
    print(f"calibration rows written to {out}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    root = args.root
    suite = root / "evals" / "support.yaml"
    agent_script = root / "examples" / "support_agent" / "fake_script.yaml"
    judge_script = root / "examples" / "support_agent" / "fake_judge.yaml"
    common = [
        "--provider",
        "fake",
        "--script",
        str(agent_script),
        "--judge-provider",
        "fake",
        "--judge-script",
        str(judge_script),
        "--out",
        str(args.out),
    ]
    for version in ("v1", "v2"):
        run_dir = args.out / f"demo-{version}"
        for name in ("results.jsonl", "envelopes.jsonl"):
            if (run_dir / name).exists():
                (run_dir / name).write_text("", encoding="utf-8")  # refresh by overwrite
        rc = main(
            [
                "run",
                str(suite),
                "--prompt-version",
                version,
                "--run-id",
                f"demo-{version}",
                "--resume",
                *common,
            ]
        )
        if rc != 0:
            return rc
    v1, v2 = args.out / "demo-v1", args.out / "demo-v2"
    main(
        [
            "report",
            str(v2),
            "--baseline",
            str(v1),
            "--suite",
            str(suite),
            "--out",
            str(args.out / "report.html"),
        ]
    )
    print("--- gate: v2 against itself")
    same = main(["gate", str(v2), str(v2), "--suite", str(suite)])
    print("--- gate: v1 as the candidate, v2 as the baseline (quality drop)")
    drop = main(["gate", str(v2), str(v1), "--suite", str(suite)])
    print(f"demo gate exit codes: same run {same}, quality drop {drop}")
    return 0 if (same, drop) == (0, 1) else 1


def cmd_results_row(args: argparse.Namespace) -> int:
    print(raw_value(args.raw))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aeh", description="agent eval harness")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="run a suite against its target")
    p.add_argument("suite", type=Path)
    _add_provider_args(p, "", "fake")
    _add_provider_args(p, "judge_", None)
    _add_budget_args(p)
    p.add_argument(
        "--prompt-version", default=None, help="passed to a python target as prompt_version"
    )
    p.add_argument("--out", type=Path, default=Path("results"))
    p.add_argument("--run-id", default=None)
    p.add_argument("--timeout", type=float, default=120.0, help="seconds per case")
    p.add_argument("--resume", action="store_true", help="skip cases already in results.jsonl")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("grade", help="re-grade rules and judge the answers of a run")
    p.add_argument("run", type=Path)
    p.add_argument("--suite", type=Path, required=True)
    _add_provider_args(p, "judge_", None)
    _add_budget_args(p)
    p.add_argument("--only", default=None, help="judge only these case ids (comma list)")
    p.set_defaults(func=cmd_grade)

    p = sub.add_parser("report", help="write the single-file HTML report of a run")
    p.add_argument("run", type=Path)
    p.add_argument("--baseline", type=Path, default=None)
    p.add_argument("--suite", type=Path, default=None)
    p.add_argument("--out", type=Path, default=None)
    p.set_defaults(func=cmd_report)

    for name, func, text in (
        ("diff", cmd_diff, "compare two runs case by case"),
        ("gate", cmd_gate, "CI gate: exit 1 on a quality drop or a missing case"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("baseline", type=Path)
        p.add_argument("candidate", type=Path)
        p.add_argument("--suite", type=Path, default=None, help="every suite case is expected")
        if name == "gate":
            p.add_argument(
                "--max-drop", type=float, default=0.0, help="allowed pass-rate drop, 0..1"
            )
            p.add_argument("--min-pass-rate", type=float, default=None)
            p.add_argument("--no-regressions", action="store_true")
        p.set_defaults(func=func)

    p = sub.add_parser("human", help="human review queue: export CSV, import verdicts")
    p.add_argument("action", choices=["export", "import"])
    p.add_argument("run", type=Path)
    p.add_argument("file", type=Path)
    p.add_argument("--flagged", action="store_true", help="export only flagged and errored cases")
    p.set_defaults(func=cmd_human)

    p = sub.add_parser("calibrate", help="judge labelled answers and print the agreement")
    p.add_argument("file", type=Path)
    _add_provider_args(p, "judge_", "fake")
    _add_budget_args(p)
    p.add_argument("--out", type=Path, default=Path("results/tmp/calibration"))
    p.set_defaults(func=cmd_calibrate)

    p = sub.add_parser("results-row", help="print the docs/RESULTS.md value a raw file backs")
    p.add_argument("raw", type=Path)
    p.set_defaults(func=cmd_results_row)

    p = sub.add_parser("demo", help="offline demo: fake runs of prompt v1 and v2, report, gate")
    p.add_argument("--out", type=Path, default=Path("results/tmp/demo"))
    p.add_argument(
        "--root", type=Path, default=Path("."), help="repo root (holds evals/, examples/)"
    )
    p.set_defaults(func=cmd_demo)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (CaseFileError, ResultsError, RunError, ProviderError, HumanQueueError) as exc:
        print(f"aeh: error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"aeh: error: {type(exc).__name__}: {exc.strerror or exc}", file=sys.stderr)
        return 2
