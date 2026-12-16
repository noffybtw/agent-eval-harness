"""Rule graders: contains, forbid, regex, max_lines, json_schema. Never raise on any text."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from ..cases import Check

_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}


@dataclass(frozen=True)
class CheckResult:
    kind: str
    label: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def schema_problem(value: Any, schema: dict[str, Any], where: str = "$") -> str | None:
    """First mismatch of value against the supported schema subset, or None."""
    kind = schema.get("type")
    if kind is not None:
        ok = isinstance(value, _TYPES[kind])
        if kind in ("integer", "number") and isinstance(value, bool):
            ok = False
        if not ok:
            return f"{where} is not {kind}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} is not one of {schema['enum']}"
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                return f"{where}.{key} is missing"
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                problem = schema_problem(value[key], sub, f"{where}.{key}")
                if problem:
                    return problem
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            problem = schema_problem(item, schema["items"], f"{where}[{i}]")
            if problem:
                return problem
    return None


def grade_check(text: str, check: Check) -> CheckResult:
    label = check.label()
    if not isinstance(text, str):
        return CheckResult(check.kind, label, False, "answer is not text")
    try:
        if check.kind == "contains":
            ok = check.value.casefold() in text.casefold()
            return CheckResult(check.kind, label, ok, "found" if ok else "required text missing")
        if check.kind == "forbid":
            ok = check.value.casefold() not in text.casefold()
            return CheckResult(check.kind, label, ok, "absent" if ok else "forbidden text present")
        if check.kind == "regex":
            ok = re.search(check.value, text) is not None
            return CheckResult(check.kind, label, ok, "matched" if ok else "no match")
        if check.kind == "max_lines":
            n = sum(1 for line in text.splitlines() if line.strip())
            ok = n <= check.value
            return CheckResult(check.kind, label, ok, f"{n} non-empty lines")
        try:
            value = json.loads(text)
        except ValueError:
            return CheckResult(check.kind, label, False, "answer is not valid JSON")
        problem = schema_problem(value, check.value)
        return CheckResult(check.kind, label, problem is None, problem or "valid")
    except Exception as exc:  # a grader reports, it never crashes the run
        return CheckResult(check.kind, label, False, f"grader error: {type(exc).__name__}")


def grade_rules(text: str, checks: list[Check]) -> list[CheckResult]:
    return [grade_check(text, c) for c in checks]
