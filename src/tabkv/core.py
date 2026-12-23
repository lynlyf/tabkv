"""Core streaming and batch parser orchestration for TabKV documents."""

import logging
from collections.abc import Callable, Iterator, Mapping
from itertools import islice
from types import MappingProxyType
from typing import IO, Any, TypeVar

from .datatypes import DEFAULT_TYPE_HANDLERS, TypeHandler
from .directives import Directives, parse_directives
from .errors import TabKVError, TabKVSyntaxError
from .lexer import is_valid_key, strip_for_delimiter
from .records import (
    _parse_columnar_entry,
    _parse_common_vars,
    _parse_key_value_entry,
    prepare_common_context,
    process_single_entry,
)
from .result import Result

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

_COMMENT_PREFIX = "#"
_DIRECTIVE_PREFIX = "#:"
_PARTITION_MARKER = "#:-"

DEFAULT_MAX_ERRORS = 50

DEFAULT_CONFIG: Mapping[str, Any] = MappingProxyType(
    {
        "allow_unknown_directive": False,
        "allow_duplicate_vars": False,
        "allow_undefined_vars": False,
        "coerce_int": False,
        "type_handlers": MappingProxyType(DEFAULT_TYPE_HANDLERS.copy()),
        "key_normalizer": None,
        "on_type_error": None,
        "on_error": None,
    }
)


class Parser:
    """Unified streaming & batch parser for TabKV (Tabular Key-Value Format)."""

    def __init__(self, **kwargs: Any) -> None:
        unknown = set(kwargs) - set(DEFAULT_CONFIG)
        if unknown:
            names = ", ".join(sorted(unknown))
            raise TypeError(f"Unknown Parser configuration option(s): {names}")
        self.config: dict[str, Any] = {**DEFAULT_CONFIG, **kwargs}
        self.config["type_handlers"] = {
            **DEFAULT_CONFIG["type_handlers"],
            **(kwargs.get("type_handlers") or {}),
        }

    def register_type_handler(
        self,
        type_name: str,
        type_handler: TypeHandler,
    ) -> None:
        """Registers a custom type handler for a specific type name."""
        if not isinstance(type_name, str):
            raise TypeError("type_name must be a string")
        if not is_valid_key(type_name):
            raise ValueError(f"Invalid type name {type_name!r}.")
        if not callable(type_handler):
            raise TypeError("handler must be callable")
        self.config["type_handlers"][type_name] = type_handler
        logger.debug(f"Registered type handler for '{type_name}'")

    def _run_with_error_hook(self, fn: Callable[[], _T]) -> _T:
        try:
            return fn()
        except TabKVError as e:
            if self.config["on_error"]:
                self.config["on_error"](e)
            raise

    def loads(self, s: str, *, limit: int | None = None) -> Result:
        """Parses a TabKV string (optionally stopping after `limit` entries)."""
        lines = ((line, i + 1) for i, line in enumerate(s.splitlines()))
        return self._collect(lines, limit=limit)

    def load(self, fp: IO[str], *, limit: int | None = None) -> Result:
        """Parses a TabKV file-like object (optionally capped at `limit` entries)."""
        lines = ((line.rstrip("\r\n"), i + 1) for i, line in enumerate(fp))
        return self._collect(lines, limit=limit)

    def load_stream(
        self, fp: IO[str], *, merge_common: bool = True
    ) -> Iterator[dict[str, Any]]:
        """Streams entries one by one from a file-like object with O(1) entry memory."""
        lines = ((line.rstrip("\r\n"), i + 1) for i, line in enumerate(fp))
        try:
            _, common_vars, _, entries_iter = self._open_stream(lines)
            for entry in entries_iter:
                yield {**common_vars, **entry} if merge_common else entry
        except TabKVError as e:
            if self.config["on_error"]:
                self.config["on_error"](e)
            raise

    def inspect_schema(self, fp: IO[str]) -> dict[str, Any]:
        """Reads only the header/directives to return a compact schema summary."""
        lines = ((line.rstrip("\r\n"), i + 1) for i, line in enumerate(fp))

        def _run() -> dict[str, Any]:
            directives, common_vars, _, _ = self._open_stream(lines)
            return {
                "delimiter": directives.delimiter,
                "columns": [
                    {"name": name, "type": col_type or "str"}
                    for name, col_type in directives.column_definitions
                ],
                "types": dict(directives.datatype_definitions),
                "common_vars": list(common_vars.keys()),
            }

        return self._run_with_error_hook(_run)

    def check(self, fp: IO[str]) -> dict[str, Any]:
        """Validates a TabKV stream with O(1) memory and returns a summary."""
        lines = ((line.rstrip("\r\n"), i + 1) for i, line in enumerate(fp))

        def _run() -> dict[str, Any]:
            _, common_vars, _, entries_iter = self._open_stream(lines)
            count = sum(1 for _ in entries_iter)
            return {
                "ok": True,
                "common_vars": len(common_vars),
                "entries": count,
            }

        return self._run_with_error_hook(_run)

    def check_all(
        self, fp: IO[str], *, max_errors: int = DEFAULT_MAX_ERRORS
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Validates a TabKV stream collecting up to `max_errors` errors."""
        if max_errors < 0:
            raise ValueError("max_errors must be >= 0 (0 for unlimited).")
        lines = ((line.rstrip("\r\n"), i + 1) for i, line in enumerate(fp))
        errors: list[dict[str, Any]] = []
        total_errors = 0

        def _record(err: TabKVError) -> None:
            nonlocal total_errors
            total_errors += 1
            if max_errors == 0 or len(errors) < max_errors:
                errors.append(err.to_dict())

        _, common_vars, _, entries_iter = self._open_stream(
            lines, on_row_error=_record, on_header_error=_record
        )
        count = sum(1 for _ in entries_iter)

        return {
            "ok": total_errors == 0,
            "common_vars": len(common_vars),
            "entries": count,
            "error_count": total_errors,
            "truncated": total_errors > len(errors),
        }, errors

    def _collect(
        self, lines: Iterator[tuple[str, int]], *, limit: int | None = None
    ) -> Result:
        if limit is not None and limit < 0:
            raise ValueError("limit must be >= 0.")

        def _run() -> Result:
            directives, common_vars, column_names, entries_iter = self._open_stream(
                lines
            )
            entries = (
                list(islice(entries_iter, limit))
                if limit is not None
                else list(entries_iter)
            )
            return Result(
                common_vars=common_vars,
                entries=entries,
                directives=directives,
                column_names=column_names,
            )

        return self._run_with_error_hook(_run)

    def _open_stream(
        self,
        lines: Iterator[tuple[str, int]],
        *,
        on_row_error: Callable[[TabKVError], None] | None = None,
        on_header_error: Callable[[TabKVError], None] | None = None,
    ) -> tuple[Directives, dict[str, Any], list[str], Iterator[dict[str, Any]]]:
        """Parses the header up to `#:-` and returns a lazy entry iterator."""
        directive_lines: list[tuple[str, int]] = []
        common_lines: list[tuple[str, int]] = []
        has_partition = False

        for raw_line, line_num in lines:
            if line_num == 1 and raw_line.startswith("\ufeff"):
                err = TabKVSyntaxError(
                    "UTF-8 BOM is not allowed; save input as UTF-8 without BOM.",
                    line_num,
                )
                if on_header_error is not None:
                    on_header_error(err)
                    raw_line = raw_line.removeprefix("\ufeff")
                else:
                    raise err
            ltrimmed = raw_line.lstrip(" \t")
            if not ltrimmed:
                continue

            if ltrimmed.startswith(_DIRECTIVE_PREFIX):
                if ltrimmed.startswith(_PARTITION_MARKER):
                    has_partition = True
                    break
                upper = ltrimmed.upper()
                if upper.startswith(("#:D:", "#:DELIMITER:")):
                    directive_lines.append((ltrimmed.rstrip(" "), line_num))
                else:
                    directive_lines.append((ltrimmed.rstrip(), line_num))
                continue

            if ltrimmed.startswith(_COMMENT_PREFIX):
                continue

            common_lines.append((raw_line.strip(), line_num))

        directives = parse_directives(
            directive_lines, self.config, error_collector=on_header_error
        )
        raw_common, raw_common_types, raw_common_quoted, common_line_nums = (
            _parse_common_vars(
                common_lines, self.config, error_collector=on_header_error
            )
        )
        (
            normalized_string_vars,
            final_common_vars,
            normalized_column_names,
            normalized_column_types,
            datatype_definitions,
        ) = prepare_common_context(
            raw_common,
            raw_common_types,
            raw_common_quoted,
            common_line_nums,
            directives,
            self.config,
            error_collector=on_header_error,
        )

        if not has_partition:
            return directives, final_common_vars, normalized_column_names, iter(())

        delimiter = directives.delimiter
        column_definitions = directives.column_definitions

        def _emit(text: str, line_num: int) -> dict[str, Any]:
            if column_definitions:
                entry_raw, entry_quoted = _parse_columnar_entry(
                    text, line_num, delimiter, columns=column_definitions
                )
                inline_types: dict[str, str] = {}
            else:
                entry_raw, inline_types, entry_quoted = _parse_key_value_entry(
                    text, line_num, delimiter, config=self.config
                )
            return process_single_entry(
                entry_raw=entry_raw,
                inline_entry_types=inline_types,
                entry_quoted_flags=entry_quoted,
                line_num=line_num,
                normalized_string_vars=normalized_string_vars,
                column_types=normalized_column_types,
                datatype_definitions=datatype_definitions,
                config=self.config,
            )

        def _entry_iter() -> Iterator[dict[str, Any]]:
            for raw_line, line_num in lines:
                stripped = strip_for_delimiter(raw_line, delimiter)
                if not stripped:
                    continue

                if stripped.startswith(_DIRECTIVE_PREFIX):
                    if stripped.startswith(_PARTITION_MARKER):
                        break
                    err = TabKVSyntaxError(
                        f"Directives are only allowed in the header before "
                        f"'{_PARTITION_MARKER}': '{stripped}'.",
                        line_num,
                    )
                    if on_row_error is not None:
                        on_row_error(err)
                        continue
                    raise err

                if stripped.startswith(_COMMENT_PREFIX):
                    continue

                if on_row_error is not None:
                    try:
                        yield _emit(stripped, line_num)
                    except TabKVError as e:
                        on_row_error(e)
                else:
                    yield _emit(stripped, line_num)

        return directives, final_common_vars, normalized_column_names, _entry_iter()


def loads(s: str, *, limit: int | None = None, **kwargs: Any) -> Result:
    """Convenience function for parsing a TabKV string."""
    return Parser(**kwargs).loads(s, limit=limit)


def load(fp: IO[str], *, limit: int | None = None, **kwargs: Any) -> Result:
    """Convenience function for parsing a TabKV file-like object."""
    return Parser(**kwargs).load(fp, limit=limit)


def load_stream(
    fp: IO[str], *, merge_common: bool = True, **kwargs: Any
) -> Iterator[dict[str, Any]]:
    """Convenience function for streaming entries from a TabKV file-like object."""
    return Parser(**kwargs).load_stream(fp, merge_common=merge_common)
