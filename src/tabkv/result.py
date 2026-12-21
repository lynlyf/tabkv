"""Parsed document container (`Result`) and JSON export helpers for TabKV."""

import copy
import datetime
import json
from collections.abc import Iterator
from typing import Any

from .directives import Directives


def json_default(obj: Any) -> Any:
    """Serializes temporal TabKV values to ISO-8601 strings for `json.dumps`."""
    if isinstance(obj, (datetime.datetime, datetime.date, datetime.time)):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


class Result:
    """Represents parsed TabKV data (common variables, entries, and directives)."""

    def __init__(
        self,
        common_vars: dict[str, Any],
        entries: list[dict[str, Any]],
        directives: Directives | None = None,
        column_names: list[str] | None = None,
    ) -> None:
        self._common_vars = common_vars
        self._entries = entries
        self._directives = directives if directives is not None else Directives()
        self._column_names = (
            list(column_names)
            if column_names is not None
            else [name for name, _ in self._directives.column_definitions]
        )

    @property
    def common_vars(self) -> dict[str, Any]:
        """Returns the common variables dictionary."""
        return self._common_vars

    @property
    def entries(self) -> list[dict[str, Any]]:
        """Returns the list of parsed data entries."""
        return self._entries

    @property
    def directives(self) -> Directives:
        """Returns parsed header directives associated with this result."""
        return self._directives

    def __iter__(self) -> Iterator[dict[str, Any]]:
        """Iterates over entries with common variables merged into each."""
        for entry in self._entries:
            yield {**self._common_vars, **entry}

    def to_records(self) -> list[dict[str, Any]]:
        """Converts parsed data into a list of merged record dicts."""
        return list(self)

    def to_columnar(self) -> dict[str, list[Any]]:
        """Converts parsed data into a column-oriented dict of lists."""
        if not self._entries:
            return {}

        columnar_data: dict[str, list[Any]] = {}
        if self._column_names:
            all_column_names = list(self._column_names)
        else:
            unique_keys: set[str] = set()
            for entry in self._entries:
                unique_keys.update(entry.keys())
            all_column_names = sorted(unique_keys)

        for col_name in all_column_names:
            columnar_data[col_name] = []

        for entry in self._entries:
            for col_name in all_column_names:
                columnar_data[col_name].append(entry.get(col_name, None))

        return columnar_data

    def to_dict(self) -> dict[str, Any]:
        """Returns a machine-readable representation of the parsed result."""
        return {
            "common_vars": copy.deepcopy(self._common_vars),
            "entries": copy.deepcopy(self._entries),
        }

    def to_json(self, indent: int | None = None) -> str:
        """Serializes the parsed result to JSON (temporal types as ISO-8601)."""
        return json.dumps(
            self.to_dict(),
            ensure_ascii=False,
            indent=indent,
            allow_nan=False,
            default=json_default,
        )

    def get(self, key: str, default: Any = None) -> Any:
        """Retrieves a common variable by key."""
        return self._common_vars.get(key, default)

    def get_entry(self, index: int) -> dict[str, Any] | None:
        """Retrieves a specific entry by index (supports negative indexing)."""
        if index < 0:
            index += len(self._entries)
        if 0 <= index < len(self._entries):
            return copy.deepcopy(self._entries[index])
        return None

    def __len__(self) -> int:
        return len(self._entries)

    def __getitem__(self, key: int | str) -> Any:
        if isinstance(key, bool):
            raise TypeError(
                "Key must be an integer (for entry index) or a string (for common var)."
            )
        if isinstance(key, int):
            return self.get_entry(key)
        if isinstance(key, str):
            return self.get(key)
        raise TypeError(
            "Key must be an integer (for entry index) or a string (for common var)."
        )

    def __str__(self) -> str:
        return (
            f"Result: {len(self._entries)} entry(ies), "
            f"{len(self._common_vars)} common variable(s)."
        )

    def __repr__(self) -> str:
        common_vars_repr = (
            f"{{...{len(self._common_vars)} items...}}"
            if len(self._common_vars) > 2
            else repr(self._common_vars)
        )
        entries_repr = (
            f"[...{len(self._entries)} entries...]"
            if len(self._entries) > 2
            else repr(self._entries)
        )
        return (
            f"Result(common_vars={common_vars_repr}, entries={entries_repr}, "
            f"directives={self._directives!r})"
        )
