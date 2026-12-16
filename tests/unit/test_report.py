from __future__ import annotations

import re

from conftest import row, write_run

from agent_eval_harness.report import render_report, write_report


def test_report_is_one_file_without_scripts_or_external_resources(tmp_path):
    run = write_run(tmp_path / "r", [row("a"), row("b", passed=False)])
    html = write_report(run, tmp_path / "out" / "report.html").read_text()
    assert html.startswith("<!DOCTYPE html>") and html.rstrip().endswith("</html>")
    assert "<script" not in html.lower()
    assert not re.search(r"(?i)\b(src|href)\s*=", html)
    assert "<link" not in html.lower() and "@import" not in html


def test_report_escapes_answers(tmp_path):
    run = write_run(tmp_path / "r", [row("a", output="<script>alert(1)</script> & <b>")])
    html = render_report(run)
    assert "<script>alert" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &lt;b&gt;" in html


def test_report_holds_no_file_path(tmp_path):
    run = write_run(tmp_path / "r", [row("a")])
    html = render_report(run, baseline=run)
    assert str(tmp_path) not in html and "/home/" not in html and "/tmp/" not in html


def test_report_totals_match_the_rows(tmp_path):
    rows = [
        row("a", latency_ms=100, cost_usd=0.25, judge={"verdict": "pass", "cost_usd": 0.125}),
        row("b", latency_ms=300, cost_usd=0.5, passed=False),
        row("c", latency_ms=200, cost_usd=None, error="timeout"),
        row("d", latency_ms=400, cost_usd=0.0625),
    ]
    html = render_report(write_run(tmp_path / "r", rows))
    summary = html.split("<h2>Summary</h2>", 1)[1].split("</table>", 1)[0]
    cells = re.findall(r'<td class="num">([^<]*)</td>', summary)
    # cases, passed, failed, errors, missing, pass rate, cost, rows without cost, p50, p95
    assert cells == ["4", "2", "1", "1", "0", "50.0%", "0.937500", "1", "200", "400"]


def test_report_against_baseline_lists_changes(tmp_path):
    base = write_run(tmp_path / "base", [row("a"), row("b")])
    cand = write_run(tmp_path / "cand", [row("a", passed=False)])
    html = render_report(cand, baseline=base)
    assert "Against baseline base" in html
    assert '<td>a</td><td class="pass">pass</td><td class="fail">fail</td>' in html
    assert '<td>b</td><td class="pass">pass</td><td class="missing">missing</td>' in html
