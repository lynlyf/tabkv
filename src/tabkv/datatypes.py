"""Built-in type converters and nullable type-spec parsing for TabKV values."""

import datetime
import json
import re
from collections.abc import Callable
from typing import Any

TypeHandler = Callable[[str, dict[str, Any]], Any]

_INT_PATTERN = re.compile(r"^[+-]?[0-9]+$")
_FLOAT_PATTERN = re.compile(
    r"^[+-]?(?:(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|inf|infinity|nan)$",
    re.IGNORECASE,
)
_DATE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d"),
    (re.compile(r"^\d{4}/\d{2}/\d{2}$"), "%Y/%m/%d"),
)
_DATETIME_ISO_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})?$"
)
_DATETIME_ALT_PATTERN = re.compile(r"^\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}$")
_DATETIME_ALT_FORMAT = "%Y/%m/%d %H:%M:%S"
_TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?$")


def parse_type_spec(type_spec: str) -> tuple[str, bool]:
    """Splits optional nullable suffix `?` into `(base_type, is_nullable)`."""
    if type_spec.endswith("?"):
        return type_spec[:-1].strip(), True
    return type_spec, False


def _to_int(value_string: str, config: dict[str, Any]) -> int:
    """Converts a strict ASCII decimal string to an integer."""
    if config.get("coerce_int"):
        try:
            return int(float(value_string))
        except (ValueError, OverflowError) as e:
            raise ValueError(f"Invalid int format: '{value_string}'") from e
    if not _INT_PATTERN.match(value_string):
        raise ValueError(f"Invalid int format: '{value_string}'")
    return int(value_string)


def _to_float(value_string: str, config: dict[str, Any]) -> float:
    """Converts a strict ASCII float (no underscores) to a float."""
    if not _FLOAT_PATTERN.match(value_string):
        raise ValueError(f"Invalid float format: '{value_string}'")
    return float(value_string)


def _to_bool(value_string: str, config: dict[str, Any]) -> bool:
    """Converts a string to a boolean (case-insensitive)."""
    normalized_value = value_string.lower()
    if normalized_value in ("true", "yes", "on", "1"):
        return True
    if normalized_value in ("false", "no", "off", "0"):
        return False
    raise ValueError(
        f"Invalid bool format: '{value_string}'. "
        "Expected true/false, yes/no, on/off, or 1/0."
    )


def _to_str(value_string: str, config: dict[str, Any]) -> str:
    """Returns the string as is."""
    return value_string


def _to_list(value_string: str, config: dict[str, Any]) -> list[Any]:
    """Converts a JSON-formatted string to a list."""
    try:
        result = json.loads(value_string)
        if not isinstance(result, list):
            raise ValueError(f"Parsed JSON is not a list: '{value_string}'")
        return result
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON list format: '{value_string}'") from e


def _to_dict(value_string: str, config: dict[str, Any]) -> dict[str, Any]:
    """Converts a JSON-formatted string to a dictionary."""
    try:
        result = json.loads(value_string)
        if not isinstance(result, dict):
            raise ValueError(f"Parsed JSON is not a dict: '{value_string}'")
        return result
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON dict format: '{value_string}'") from e


def _to_datetime(value_string: str, config: dict[str, Any]) -> datetime.datetime:
    """Converts an ISO-8601 (or YYYY/MM/DD HH:MM:SS) string to a datetime object."""
    if _DATETIME_ISO_PATTERN.match(value_string):
        normalized = (
            value_string[:-1] + "+00:00" if value_string.endswith("Z") else value_string
        )
        try:
            return datetime.datetime.fromisoformat(normalized)
        except ValueError:
            pass
    if _DATETIME_ALT_PATTERN.match(value_string):
        try:
            return datetime.datetime.strptime(value_string, _DATETIME_ALT_FORMAT)
        except ValueError:
            pass
    raise ValueError(
        f"Invalid datetime format: '{value_string}'. "
        "Expected 'YYYY-MM-DD[T| ]HH:MM:SS[.ffffff][Z|+-HH:MM]' "
        "or 'YYYY/MM/DD HH:MM:SS'."
    )


def _to_date(value_string: str, config: dict[str, Any]) -> datetime.date:
    """Converts a strict zero-padded YYYY-MM-DD or YYYY/MM/DD string to a date."""
    for pattern, fmt in _DATE_PATTERNS:
        if pattern.match(value_string):
            try:
                return datetime.datetime.strptime(value_string, fmt).date()
            except ValueError:
                break
    raise ValueError(
        f"Invalid date format: '{value_string}'. Expected YYYY-MM-DD or YYYY/MM/DD."
    )


def _to_time(value_string: str, config: dict[str, Any]) -> datetime.time:
    """Converts a strict HH:MM[:SS[.ffffff]] string to a time object."""
    if _TIME_PATTERN.match(value_string):
        try:
            return datetime.time.fromisoformat(value_string)
        except ValueError:
            pass
    raise ValueError(
        f"Invalid time format: '{value_string}'. Expected 'HH:MM[:SS[.ffffff]]'."
    )


DEFAULT_TYPE_HANDLERS: dict[str, TypeHandler] = {
    "int": _to_int,
    "float": _to_float,
    "bool": _to_bool,
    "str": _to_str,
    "list": _to_list,
    "dict": _to_dict,
    "datetime": _to_datetime,
    "date": _to_date,
    "time": _to_time,
}
