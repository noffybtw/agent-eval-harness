"""YAML case files: schema and validation (pydantic).

A suite file holds `suite`, an optional default `target`, an optional `judge` rubric and `cases`.
Each check is written as a one-key mapping: `contains`, `forbid` (case-insensitive substrings),
`regex` (Python syntax, searched), `max_lines` (non-empty lines) or `json_schema` (a small subset:
type, required, properties, items, enum). A calibration file holds labelled answers for the judge.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)

CHECK_KINDS = ("contains", "forbid", "regex", "max_lines", "json_schema")
SCHEMA_KEYS = {"type", "required", "properties", "items", "enum"}
SCHEMA_TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}
CASE_ID = r"^[a-z0-9][a-z0-9_.-]{0,63}$"
# A repeated group that itself holds a repeat, e.g. (a+)+ or (\w*)*: catastrophic backtracking.
NESTED_REPEAT = re.compile(r"\((?:[^()\\]|\\.)*[+*}](?:[^()\\]|\\.)*\)(?:[+*]|\{\d*,)")


class CaseFileError(ValueError):
    """A case or calibration file is missing, not YAML, or fails the schema."""


def _check_schema(schema: Any, where: str = "json_schema") -> None:
    if not isinstance(schema, dict):
        raise ValueError(f"{where} must be a mapping")
    unknown = set(schema) - SCHEMA_KEYS
    if unknown:
        raise ValueError(f"{where}: unsupported keys {sorted(unknown)}")
    if "type" in schema and schema["type"] not in SCHEMA_TYPES:
        raise ValueError(f"{where}: unknown type {schema['type']!r}")
    req = schema.get("required", [])
    if not isinstance(req, list) or not all(isinstance(r, str) for r in req):
        raise ValueError(f"{where}: required must be a list of strings")
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        raise ValueError(f"{where}: properties must be a mapping")
    for key, sub in props.items():
        _check_schema(sub, f"{where}.properties.{key}")
    if "items" in schema:
        _check_schema(schema["items"], f"{where}.items")
    if "enum" in schema and not isinstance(schema["enum"], list):
        raise ValueError(f"{where}: enum must be a list")


class Check(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["contains", "forbid", "regex", "max_lines", "json_schema"]
    value: Any

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        if isinstance(data, dict) and "kind" not in data:
            if len(data) != 1:
                raise ValueError(f"a check is one key out of {list(CHECK_KINDS)}")
            ((kind, value),) = data.items()
            return {"kind": kind, "value": value}
        return data

    @model_validator(mode="after")
    def _value_fits_kind(self) -> Check:
        v = self.value
        if self.kind in ("contains", "forbid"):
            if not isinstance(v, str) or not v.strip():
                raise ValueError(f"{self.kind} needs a non-empty string")
        elif self.kind == "regex":
            if not isinstance(v, str) or not v:
                raise ValueError("regex needs a pattern string")
            try:
                re.compile(v)
            except re.error as exc:
                raise ValueError(f"regex does not compile: {exc}") from exc
            if NESTED_REPEAT.search(v):
                raise ValueError("regex repeats a group that holds a repeat (slow on some text)")
        elif self.kind == "max_lines":
            if not isinstance(v, int) or isinstance(v, bool) or v < 1:
                raise ValueError("max_lines needs a positive integer")
        else:
            _check_schema(v)
        return self

    def label(self) -> str:
        return f"{self.kind}: {self.value}" if self.kind != "json_schema" else "json_schema"


class TargetSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["command", "python", "http"]
    argv: list[str] | None = None
    ref: str | None = None
    path: str | None = None
    kwargs: dict[str, Any] = Field(default_factory=dict)
    url: str | None = None
    field: str = "output"

    @model_validator(mode="after")
    def _fields_for_kind(self) -> TargetSpec:
        if self.kind == "command" and not self.argv:
            raise ValueError("command target needs argv")
        if self.kind == "python" and (not self.ref or ":" not in self.ref):
            raise ValueError("python target needs ref 'module:function'")
        if self.kind == "http" and not (self.url or "").startswith(("http://", "https://")):
            raise ValueError("http target needs an http:// or https:// url")
        return self


class JudgeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rubric: str = Field(min_length=1)


class Case(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=CASE_ID)
    input: str = Field(min_length=1)
    checks: list[Check] = Field(default_factory=list)
    rubric: str | None = None
    human: bool = False
    tags: list[str] = Field(default_factory=list)


class Suite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suite: str = Field(min_length=1)
    description: str = ""
    target: TargetSpec | None = None
    judge: JudgeSpec | None = None
    cases: list[Case] = Field(min_length=1)
    _source: Path | None = PrivateAttr(default=None)

    @field_validator("cases")
    @classmethod
    def _unique_ids(cls, cases: list[Case]) -> list[Case]:
        seen: set[str] = set()
        for c in cases:
            if c.id in seen:
                raise ValueError(f"duplicate case id {c.id!r}")
            seen.add(c.id)
        return cases

    @property
    def source(self) -> Path | None:
        return self._source

    def ids(self) -> list[str]:
        return [c.id for c in self.cases]

    def rubric_for(self, case: Case) -> str | None:
        return case.rubric or (self.judge.rubric if self.judge else None)


class CalibrationItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=CASE_ID)
    question: str = Field(min_length=1)
    answer: str
    rubric: str = Field(min_length=1)
    label: Literal["pass", "fail"]


class Calibration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calibration: str = Field(min_length=1)
    items: list[CalibrationItem] = Field(min_length=1)

    @field_validator("items")
    @classmethod
    def _unique_ids(cls, items: list[CalibrationItem]) -> list[CalibrationItem]:
        ids = [i.id for i in items]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate calibration item id")
        return items


def _read_yaml(path: Path) -> Any:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CaseFileError(f"cannot read {Path(path).name}: {type(exc).__name__}") from exc
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise CaseFileError(f"{Path(path).name} is not valid YAML") from exc


def _errors(exc: ValidationError) -> str:
    parts = []
    for e in exc.errors()[:5]:
        loc = ".".join(str(p) for p in e["loc"])
        parts.append(f"{loc}: {e['msg']}")
    return "; ".join(parts)


def load_suite(path: Path) -> Suite:
    data = _read_yaml(path)
    if not isinstance(data, dict):
        raise CaseFileError(f"{Path(path).name}: top level must be a mapping")
    try:
        suite = Suite.model_validate(data)
    except ValidationError as exc:
        raise CaseFileError(f"{Path(path).name}: {_errors(exc)}") from exc
    suite._source = Path(path)
    return suite


def load_calibration(path: Path) -> Calibration:
    data = _read_yaml(path)
    if not isinstance(data, dict):
        raise CaseFileError(f"{Path(path).name}: top level must be a mapping")
    try:
        return Calibration.model_validate(data)
    except ValidationError as exc:
        raise CaseFileError(f"{Path(path).name}: {_errors(exc)}") from exc
