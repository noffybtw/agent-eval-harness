"""CI gate over a diff: exit 0 only if no case is missing and quality did not drop."""

from __future__ import annotations

from dataclasses import dataclass, field

from .diff import RunDiff


@dataclass(frozen=True)
class GateResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 0 if self.ok else 1


def gate(
    d: RunDiff,
    max_drop: float = 0.0,
    min_pass_rate: float | None = None,
    no_regressions: bool = False,
) -> GateResult:
    """max_drop: allowed fall of the pass rate (0.05 = five points); min_pass_rate: floor;
    no_regressions: also fail when any single case went from pass to not pass."""
    reasons = []
    if d.missing:
        reasons.append(f"{len(d.missing)} expected case(s) missing: " + ", ".join(d.missing))
    base, cand = d.pass_rate("baseline"), d.pass_rate("candidate")
    if cand < base - max_drop - 1e-12:
        reasons.append(f"pass rate dropped {base:.1%} -> {cand:.1%} (allowed drop {max_drop:.1%})")
    if min_pass_rate is not None and cand < min_pass_rate - 1e-12:
        reasons.append(f"pass rate {cand:.1%} below the floor {min_pass_rate:.1%}")
    if no_regressions and d.regressions:
        reasons.append("regressed: " + ", ".join(c.case_id for c in d.regressions))
    if not d.expected:
        reasons.append("no expected cases")
    return GateResult(not reasons, reasons)
