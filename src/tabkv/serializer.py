"""TabKV serialization (`dumps`/`dump`) and read-only layout advisor."""

import datetime
import json
import math
from collections import Counter
from collections.abc import Iterable
from io import StringIO
from typing import IO, Any

from .errors import TabKVSyntaxError
from .lexer import is_valid_delimiter, is_valid_key
from .result import Result

_CANDIDATE_DELIMITERS: tuple[str, ...] = (",", "|", "\t")
_COLUMNAR_DENSITY_THRESHOLD = 0.8
_KV_DEFAULT_MIN_ROWS = 3
_KV_DEFAULT_MAJORITY_RATIO = 0.75


def _infer_type(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    if isinstance(value, datetime.datetime):
        return "datetime"
    if isinstance(value, datetime.date):
        return "date"
    if isinstance(value, datetime.time):
        return "time"
    return "str"


def _quote_if_needed(text: str, delimiter: str) -> str:
    needs_quote = (
        text == ""
        or text == "null"
        or text != text.strip()
        or delimiter in text
        or "${" in text
        or any(ch in text for ch in ('"', "'", "=", "\n", "\r", "\t"))
        or text.startswith("#")
    )
    if not needs_quote:
        return text
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
        .replace("${", "\\${")
    )
    return f'"{escaped}"'


def _format_value(value: Any, delimiter: str) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, (list, dict)):
        return _quote_if_needed(json.dumps(value, ensure_ascii=False), delimiter)
    return _quote_if_needed(str(value), delimiter)


def _extract_auto_common(
    entries: list[dict[str, Any]], common_vars: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if len(entries) < 2:
        return common_vars, entries

    shared_keys = set(entries[0].keys())
    for entry in entries[1:]:
        shared_keys &= entry.keys()

    hoisted: dict[str, Any] = dict(common_vars)
    hoisted_keys: set[str] = set()
    for key in entries[0]:
        if key not in shared_keys or key in hoisted:
            continue
        first = entries[0][key]
        if all(type(e[key]) is type(first) and e[key] == first for e in entries[1:]):
            hoisted[key] = first
            hoisted_keys.add(key)

    if not hoisted_keys:
        return common_vars, entries

    trimmed = [
        {k: v for k, v in entry.items() if k not in hoisted_keys} for entry in entries
    ]
    return hoisted, trimmed


def _resolve_column_types(entries: list[dict[str, Any]]) -> dict[str, str]:
    base_types: dict[str, str | None] = {}
    nullable_keys: set[str] = set()

    for entry in entries:
        for k, v in entry.items():
            if not is_valid_key(k):
                raise TabKVSyntaxError(f"Invalid key {k!r} for TabKV serialization.")
            inferred = _infer_type(v)
            if inferred is None:
                nullable_keys.add(k)
                base_types.setdefault(k, None)
            elif k not in base_types or base_types[k] is None:
                base_types[k] = inferred
            elif base_types[k] != inferred:
                base_types[k] = "str"

    for entry in entries:
        for k in base_types:
            if k not in entry:
                nullable_keys.add(k)

    resolved: dict[str, str] = {}
    for k, base in base_types.items():
        t = base or "str"
        resolved[k] = f"{t}?" if k in nullable_keys else t
    return resolved


def _validate_delimiter(delimiter: str) -> None:
    if not is_valid_delimiter(delimiter):
        raise TabKVSyntaxError(f"Invalid serializer delimiter: {delimiter!r}")


def _format_delimiter(delimiter: str) -> str:
    if delimiter == "\t":
        return '"\\t"'
    if delimiter != delimiter.strip() or "\t" in delimiter:
        escaped = (
            delimiter.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t")
        )
        return f'"{escaped}"'
    return delimiter


def _unpack_data(
    data: Any, common_vars: dict[str, Any] | None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if common_vars is not None and not isinstance(common_vars, dict):
        raise TabKVSyntaxError("common_vars must be a dict or None.")

    if isinstance(data, Result):
        entries = list(data.entries)
        merged_common = dict(data.common_vars)
        if common_vars:
            merged_common.update(common_vars)
    else:
        if isinstance(data, (str, bytes, dict)) or not isinstance(data, Iterable):
            raise TabKVSyntaxError(
                "Input data must be a Result or an iterable of dict entries."
            )
        entries = list(data)
        for idx, item in enumerate(entries):
            if not isinstance(item, dict):
                raise TabKVSyntaxError(
                    f"Entry at index {idx} must be a dict, got {type(item).__name__}."
                )
        merged_common = dict(common_vars or {})

    for key in merged_common:
        if not is_valid_key(key):
            raise TabKVSyntaxError(f"Invalid key {key!r} for TabKV serialization.")

    return entries, merged_common


def _build_header_lines(
    common_vars: dict[str, Any],
    col_types: dict[str, str],
    delimiter: str,
    columnar: bool,
) -> list[str]:
    lines: list[str] = []
    if delimiter != " ":
        lines.append(f"#:D: {_format_delimiter(delimiter)}")

    for k, v in common_vars.items():
        t = _infer_type(v)
        if t is None:
            type_hint = ":str?"
        elif t != "str":
            type_hint = f":{t}"
        else:
            type_hint = ""
        lines.append(f"{k}{type_hint} = {_format_value(v, delimiter)}")

    if columnar and col_types:
        col_defs = " ".join(f"{k}:{t}" for k, t in col_types.items())
        lines.append(f"#:C: {col_defs}")
    elif col_types:
        typed = [f"{k}:{t}" for k, t in col_types.items() if t != "str"]
        if typed:
            lines.append(f"#:T: {' '.join(typed)}")

    lines.append("#:---")
    return lines


def _format_entry_row(
    entry: dict[str, Any],
    col_types: dict[str, str],
    delimiter: str,
    joiner: str,
    columnar: bool,
) -> str:
    if columnar and col_types:
        return joiner.join(_format_value(entry.get(c), delimiter) for c in col_types)

    pairs: list[str] = []
    for k, v in entry.items():
        t = _infer_type(v)
        if t is None:
            hint = ":str?" if col_types.get(k, "str") == "str" else ""
        elif col_types.get(k, "").rstrip("?") != t and t != "str":
            hint = f":{t}"
        else:
            hint = ""
        pairs.append(f"{k}{hint}={_format_value(v, delimiter)}")
    return joiner.join(pairs)


def _row_joiner(delimiter: str) -> str:
    if delimiter == ",":
        return ", "
    if delimiter == "\t":
        return "\t"
    if delimiter == " ":
        return " "
    if delimiter != delimiter.strip():
        return delimiter
    return f" {delimiter} "


def _write_document(
    fp: IO[str],
    common_vars: dict[str, Any],
    col_types: dict[str, str],
    delimiter: str,
    columnar: bool,
    entries: Iterable[dict[str, Any]],
) -> None:
    for line in _build_header_lines(common_vars, col_types, delimiter, columnar):
        fp.write(line + "\n")

    joiner = _row_joiner(delimiter)
    for entry in entries:
        fp.write(
            _format_entry_row(entry, col_types, delimiter, joiner, columnar) + "\n"
        )


def dumps(
    data: Any,
    *,
    common_vars: dict[str, Any] | None = None,
    delimiter: str = ",",
    columnar: bool = True,
    auto_common: bool = False,
) -> str:
    """Serializes records (or a Result) into a compact TabKV string."""
    buf = StringIO()
    dump(
        data,
        buf,
        common_vars=common_vars,
        delimiter=delimiter,
        columnar=columnar,
        auto_common=auto_common,
    )
    return buf.getvalue()


def dump(
    data: Any,
    fp: IO[str],
    *,
    common_vars: dict[str, Any] | None = None,
    delimiter: str = ",",
    columnar: bool = True,
    auto_common: bool = False,
) -> None:
    """Serializes records (or a Result) to a text file-like object."""
    _validate_delimiter(delimiter)
    entries, merged_common = _unpack_data(data, common_vars)

    if auto_common and entries:
        merged_common, entries = _extract_auto_common(entries, merged_common)

    col_types = _resolve_column_types(entries)
    _write_document(fp, merged_common, col_types, delimiter, columnar, entries)


def _pick_delimiter(entries: list[dict[str, Any]]) -> tuple[str, dict[str, int]]:
    conflicts: dict[str, int] = dict.fromkeys(_CANDIDATE_DELIMITERS, 0)
    for entry in entries:
        for val in entry.values():
            if isinstance(val, str):
                text = val
            elif isinstance(val, (list, dict)):
                text = json.dumps(val, ensure_ascii=False)
            else:
                continue
            for delim in _CANDIDATE_DELIMITERS:
                if delim in text:
                    conflicts[delim] += 1
    best = min(_CANDIDATE_DELIMITERS, key=lambda d: conflicts[d])
    return best, conflicts


def _find_kv_defaults(
    entries: list[dict[str, Any]], excluded_keys: set[str]
) -> dict[str, Any]:
    if len(entries) < _KV_DEFAULT_MIN_ROWS:
        return {}
    shared = set(entries[0].keys())
    for entry in entries[1:]:
        shared &= entry.keys()
    defaults: dict[str, Any] = {}
    for key in entries[0]:
        if key not in shared or key in excluded_keys:
            continue
        counts: Counter[tuple[type, Any]] = Counter()
        skip = False
        for entry in entries:
            val = entry[key]
            if isinstance(val, float) and math.isnan(val):
                skip = True
                break
            try:
                counts[(type(val), val)] += 1
            except TypeError:
                skip = True
                break
        if skip or not counts:
            continue
        (_, top_val), top_count = counts.most_common(1)[0]
        if (
            top_count < len(entries)
            and top_count / len(entries) >= _KV_DEFAULT_MAJORITY_RATIO
        ):
            defaults[key] = top_val
    return defaults


def suggest_layout(
    data: Any, *, common_vars: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Analyzes records and returns read-only layout recommendations (no mutation)."""
    entries, base_common = _unpack_data(data, common_vars)

    if not entries:
        return {
            "rows": 0,
            "delimiter": _CANDIDATE_DELIMITERS[0],
            "columnar": True,
            "common_vars": {},
            "kv_defaults": {},
            "schema": {},
            "notes": [],
        }

    hoisted_all, trimmed = _extract_auto_common(entries, base_common)
    suggested_common = {k: v for k, v in hoisted_all.items() if k not in base_common}
    delimiter, conflicts = _pick_delimiter(trimmed)
    schema = _resolve_column_types(trimmed)

    unique_keys = set(schema.keys())
    if unique_keys:
        density = sum(len(row) / len(unique_keys) for row in trimmed) / len(trimmed)
        columnar = density >= _COLUMNAR_DENSITY_THRESHOLD
    else:
        density = 1.0
        columnar = True

    kv_defaults = _find_kv_defaults(trimmed, set(hoisted_all.keys()))

    notes: list[str] = []
    if delimiter != _CANDIDATE_DELIMITERS[0]:
        default_d = _CANDIDATE_DELIMITERS[0]
        notes.append(
            f"delimiter={delimiter!r} avoids {conflicts[default_d]} quoting "
            f"conflict(s) from {default_d!r}."
        )
    if suggested_common:
        notes.append(
            f"Constant key(s) eligible for auto_common=True: "
            f"{', '.join(suggested_common)}."
        )
    if not columnar:
        notes.append(
            f"Sparse rows (avg key coverage {density:.0%}); "
            "prefer KV mode (columnar=False)."
        )
    if kv_defaults:
        notes.append(
            f"Majority value(s) detected for KV mode defaults (not auto-applied): "
            f"{', '.join(kv_defaults)}."
        )
    nullable = [k for k, t in schema.items() if t.endswith("?")]
    if nullable:
        notes.append(f"Nullable field(s) present: {', '.join(nullable)}.")

    return {
        "rows": len(entries),
        "delimiter": delimiter,
        "columnar": columnar,
        "common_vars": suggested_common,
        "kv_defaults": kv_defaults,
        "schema": schema,
        "notes": notes,
    }
