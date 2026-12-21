"""Header directive parsing (`#:D:`, `#:C:`, `#:T:`) for TabKV documents."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .errors import TabKVError, TabKVSyntaxError
from .lexer import (
    FORBIDDEN_DELIMITER_CHARS,
    decode_value,
    is_valid_delimiter,
    is_valid_key,
    is_valid_type_spec,
)

logger = logging.getLogger(__name__)

DEFAULT_DELIMITER = " "


@dataclass(slots=True)
class Directives:
    """Parsed directives from a TabKV header."""

    delimiter: str = DEFAULT_DELIMITER
    column_definitions: list[tuple[str, str | None]] = field(default_factory=list)
    datatype_definitions: dict[str, str] = field(default_factory=dict)


def _match_prefix(line_content: str, prefixes: tuple[str, ...]) -> str | None:
    """Returns the remaining content after matching any case-insensitive prefix."""
    upper = line_content.upper()
    for prefix in prefixes:
        if upper.startswith(prefix):
            return line_content[len(prefix) :]
    return None


def parse_directives(
    directive_lines: list[tuple[str, int]],
    config: dict[str, Any],
    *,
    error_collector: Callable[[TabKVError], None] | None = None,
) -> Directives:
    """Parses directive lines from the TabKV header."""
    if not directive_lines:
        return Directives()

    delimiter: str | None = None
    column_definitions: list[tuple[str, str | None]] = []
    datatype_definitions: dict[str, str] = {}

    for line_content, line_num in directive_lines:
        line_content = line_content.strip(" ")
        try:
            if (
                rest := _match_prefix(line_content, ("#:D:", "#:DELIMITER:"))
            ) is not None:
                if delimiter is not None:
                    raise TabKVSyntaxError(
                        "Duplicate '#:D:'/'#:DELIMITER:' directive in header.",
                        line_num,
                    )
                delimiter = _parse_delimiter_directive(rest, line_num)
            elif (
                rest := _match_prefix(line_content, ("#:C:", "#:COLUMNS:"))
            ) is not None:
                if column_definitions:
                    raise TabKVSyntaxError(
                        "Duplicate '#:C:'/'#:COLUMNS:' directive in header.",
                        line_num,
                    )
                if datatype_definitions:
                    raise TabKVSyntaxError(
                        "Directives '#:C:'/'#:COLUMNS:' and '#:T:'/'#:TYPES:' are "
                        "mutually exclusive; declare column types in '#:C:' and "
                        "common variable types inline as 'key:type = value'.",
                        line_num,
                    )
                column_definitions = _parse_column_directive(rest, line_num)
            elif (
                rest := _match_prefix(line_content, ("#:T:", "#:TYPES:"))
            ) is not None:
                if column_definitions:
                    raise TabKVSyntaxError(
                        "Directives '#:C:'/'#:COLUMNS:' and '#:T:'/'#:TYPES:' are "
                        "mutually exclusive; declare column types in '#:C:' and "
                        "common variable types inline as 'key:type = value'.",
                        line_num,
                    )
                new_types = _parse_type_directive(rest, line_num)
                for k in new_types:
                    if k in datatype_definitions:
                        raise TabKVSyntaxError(
                            f"Duplicate type definition '{k}' in '#:T:'/'#:TYPES:'.",
                            line_num,
                        )
                datatype_definitions.update(new_types)
            elif config["allow_unknown_directive"]:
                logger.warning(
                    f"Line {line_num}: Unknown directive '{line_content}'. Ignoring."
                )
            else:
                raise TabKVSyntaxError(f"Unknown directive: '{line_content}'", line_num)
        except TabKVError as e:
            if error_collector is not None:
                error_collector(e)
            else:
                raise

    return Directives(
        delimiter=DEFAULT_DELIMITER if delimiter is None else delimiter,
        column_definitions=column_definitions,
        datatype_definitions=datatype_definitions,
    )


def _strip_directive_comment(
    line: str, line_num: int, *, preserve_tab: bool = False
) -> str:
    """Strips an unquoted trailing `# comment` from a directive argument line."""
    quote: str | None = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote is not None:
            if ch == "\\" and i + 1 < len(line):
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "#":
            raw = line[:i]
            return raw.strip(" ") if preserve_tab else raw.strip()
        i += 1
    if quote is not None:
        raise TabKVSyntaxError("Unterminated quoted string in directive.", line_num)
    return line.strip(" ") if preserve_tab else line.strip()


def _parse_delimiter_directive(line: str, line_num: int) -> str:
    raw = _strip_directive_comment(line, line_num, preserve_tab=True)
    if raw and all(ch == "\t" for ch in raw):
        content = raw
    else:
        content, _ = decode_value(raw, line_num=line_num)
    if not content:
        raise TabKVSyntaxError(
            "Missing delimiter specification in '#:D:' / '#:DELIMITER:' directive.",
            line_num,
        )
    if content.startswith("//") and (content.endswith("//") or content.endswith("//i")):
        raise TabKVSyntaxError(
            "Regex delimiters ('//...//') are not supported; use a literal delimiter.",
            line_num,
        )
    if not is_valid_delimiter(content):
        raise TabKVSyntaxError(
            f"Invalid delimiter {content!r}; cannot contain any of "
            f"{FORBIDDEN_DELIMITER_CHARS!r}.",
            line_num,
        )
    return content


def _parse_column_directive(line: str, line_num: int) -> list[tuple[str, str | None]]:
    content = _strip_directive_comment(line, line_num)
    if not content:
        raise TabKVSyntaxError(
            "Missing column definitions in '#:C:' / '#:COLUMNS:' directive.",
            line_num,
        )

    column_definitions: list[tuple[str, str | None]] = []
    seen_column_names: set[str] = set()

    for part in content.split():
        if ":" in part:
            col_name, col_type_raw = part.split(":", 1)
            col_type: str | None = col_type_raw.strip()
        else:
            col_name, col_type = part, None

        col_name = col_name.strip()
        if not col_name or not is_valid_key(col_name):
            raise TabKVSyntaxError(
                f"Invalid column name '{col_name}' in '#:C:' / '#:COLUMNS:' directive.",
                line_num,
            )
        if col_type is not None and (not col_type or not is_valid_type_spec(col_type)):
            hint = (
                " Definitions in '#:C:'/'#:COLUMNS:' are space-separated."
                if "," in part
                else ""
            )
            raise TabKVSyntaxError(
                f"Invalid type specification '{col_type}' "
                f"for column '{col_name}'.{hint}",
                line_num,
            )
        if col_name in seen_column_names:
            raise TabKVSyntaxError(
                f"Duplicate column name '{col_name}' in '#:C:'/'#:COLUMNS:' directive.",
                line_num,
            )

        seen_column_names.add(col_name)
        column_definitions.append((col_name, col_type))

    return column_definitions


def _parse_type_directive(line: str, line_num: int) -> dict[str, str]:
    content = _strip_directive_comment(line, line_num)
    if not content:
        raise TabKVSyntaxError(
            "Missing type definitions in '#:T:' / '#:TYPES:' directive.", line_num
        )

    type_hints: dict[str, str] = {}

    for part in content.split():
        if "=" in part:
            key, type_string = part.split("=", 1)
        elif ":" in part:
            key, type_string = part.split(":", 1)
        else:
            raise TabKVSyntaxError(
                f"Invalid format in '#:T:' / '#:TYPES:' directive: '{part}'. "
                "Expected 'key:type' or 'key=type'.",
                line_num,
            )

        key = key.strip()
        type_string = type_string.strip()
        if (
            not key
            or not type_string
            or not is_valid_key(key)
            or not is_valid_type_spec(type_string)
        ):
            hint = (
                " Definitions in '#:T:'/'#:TYPES:' are space-separated."
                if "," in part
                else ""
            )
            raise TabKVSyntaxError(
                f"Invalid key or type in '#:T:'/'#:TYPES:' directive: '{part}'.{hint}",
                line_num,
            )
        if key in type_hints:
            raise TabKVSyntaxError(
                f"Duplicate type definition '{key}' in '#:T:'/'#:TYPES:'.",
                line_num,
            )

        type_hints[key] = type_string

    return type_hints
