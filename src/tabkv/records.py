"""Header variable evaluation, entry parsing, substitution, and type conversion."""

import logging
import re
from collections.abc import Callable
from typing import Any

from .datatypes import TypeHandler, parse_type_spec
from .directives import Directives
from .errors import TabKVError, TabKVRefError, TabKVSyntaxError, TabKVTypeError
from .lexer import (
    KEY_REGEX,
    decode_value,
    is_valid_key,
    parse_assignments_with_quotes,
    split_fields_with_quotes,
    split_key_type,
)

logger = logging.getLogger(__name__)

KEY_VALUE_SEP = "="


def _normalize_key(key: str, config: dict[str, Any], line_num: int) -> str:
    normalizer = config.get("key_normalizer")
    normalized = normalizer(key) if normalizer else key
    if not normalized or not is_valid_key(normalized):
        raise TabKVSyntaxError(f"Invalid key '{key}'.", line_num)
    return normalized


def _parse_common_vars(
    lines: list[tuple[str, int]],
    config: dict[str, Any],
    *,
    error_collector: Callable[[TabKVError], None] | None = None,
) -> tuple[dict[str, Any], dict[str, str], dict[str, bool], dict[str, int]]:
    """Parses key-value pairs in the common variables section."""
    common_vars: dict[str, Any] = {}
    common_types: dict[str, str] = {}
    common_quoted: dict[str, bool] = {}
    common_line_nums: dict[str, int] = {}

    for line_content, line_num in lines:
        try:
            if KEY_VALUE_SEP not in line_content:
                raise TabKVSyntaxError(
                    f"Common variable line must be a key-value pair "
                    f"('{KEY_VALUE_SEP}' expected): '{line_content}'",
                    line_num,
                )

            raw_key, raw_val = line_content.split(KEY_VALUE_SEP, 1)
            raw_name, inline_type = split_key_type(raw_key.strip(), line_num=line_num)
            value, is_quoted = decode_value(raw_val, line_num=line_num)

            key = _normalize_key(raw_name, config, line_num)

            if key in common_vars:
                if config["allow_duplicate_vars"]:
                    logger.warning(
                        f"Line {line_num}: Duplicate common variable '{key}'. "
                        "Overwriting previous value."
                    )
                else:
                    raise TabKVSyntaxError(
                        f"Duplicate common variable '{key}' not allowed. "
                        "Set allow_duplicate_vars=True to allow.",
                        line_num,
                    )
            common_vars[key] = value
            common_quoted[key] = is_quoted
            common_line_nums[key] = line_num
            if inline_type:
                common_types[key] = inline_type
            else:
                common_types.pop(key, None)
        except TabKVError as e:
            if error_collector is not None:
                error_collector(e)
            else:
                raise
    return common_vars, common_types, common_quoted, common_line_nums


def _parse_key_value_entry(
    line: str,
    line_num: int,
    delimiter: str,
    config: dict[str, Any],
) -> tuple[dict[str, str], dict[str, str], dict[str, bool]]:
    """Parses a key-value entry line, extracting `:type` hints and quote flags."""
    raw_entry = parse_assignments_with_quotes(line, delimiter, line_num=line_num)

    entry: dict[str, str] = {}
    inline_types: dict[str, str] = {}
    quoted_flags: dict[str, bool] = {}
    seen_normalized: set[str] = set()
    for raw_key, (value, is_quoted) in raw_entry.items():
        key, inline_type = split_key_type(raw_key, line_num=line_num)
        key_norm = _normalize_key(key, config, line_num)
        if key_norm in seen_normalized:
            raise TabKVSyntaxError(f"Duplicate key '{key_norm}' in entry.", line_num)
        seen_normalized.add(key_norm)
        entry[key] = value
        quoted_flags[key] = is_quoted
        if inline_type:
            inline_types[key] = inline_type
    return entry, inline_types, quoted_flags


def _parse_columnar_entry(
    line: str,
    line_num: int,
    delimiter: str,
    columns: list[tuple[str, Any]],
) -> tuple[dict[str, str], dict[str, bool]]:
    """Parses a single columnar entry line into `(entry_dict, quoted_flags)`."""
    parts = split_fields_with_quotes(line, delimiter, line_num=line_num)

    entry: dict[str, str] = {}
    quoted_flags: dict[str, bool] = {}

    for i, (col_name, _) in enumerate(columns):
        if i < len(parts):
            val, is_quoted = parts[i]
            entry[col_name] = val if is_quoted else val.strip()
            quoted_flags[col_name] = is_quoted
        else:
            entry[col_name] = ""
            quoted_flags[col_name] = False

    if len(parts) > len(columns):
        logger.warning(
            f"Line {line_num}: Entry has more fields ({len(parts)}) than "
            f"defined columns ({len(columns)}). Extra fields will be ignored."
        )
    return entry, quoted_flags


_VAR_TOKEN_PATTERN = re.compile(rf"(\\*)(\$\{{(?:\s*({KEY_REGEX})\s*\}})?)")


def prepare_common_context(
    raw_common_vars: dict[str, Any],
    raw_common_types: dict[str, str],
    raw_common_quoted: dict[str, bool],
    common_line_nums: dict[str, int],
    directives: Directives,
    config: dict[str, Any],
    *,
    error_collector: Callable[[TabKVError], None] | None = None,
) -> tuple[
    dict[str, str],
    dict[str, Any],
    list[str],
    dict[str, str],
    dict[str, str],
]:
    """Normalizes, substitutes, and type-converts common variables once."""
    type_handlers: dict[str, TypeHandler] = config["type_handlers"]
    key_normalizer: Callable[[str], str] | None = config["key_normalizer"]
    on_type_error = config["on_type_error"]

    normalized_column_names: list[str] = []
    normalized_column_types: dict[str, str] = {}
    seen_columns: set[str] = set()
    for col_name, col_type in directives.column_definitions:
        col_norm = key_normalizer(col_name) if key_normalizer else col_name
        if col_norm in seen_columns:
            err = TabKVSyntaxError(
                f"Duplicate normalized column name '{col_norm}' "
                "in '#:C:'/'#:COLUMNS:' directive."
            )
            if error_collector is not None:
                error_collector(err)
            else:
                raise err
            continue
        seen_columns.add(col_norm)
        normalized_column_names.append(col_norm)
        if col_type:
            normalized_column_types[col_norm] = col_type

    normalized_datatype_definitions: dict[str, str] = {}
    for k, v in directives.datatype_definitions.items():
        k_norm = key_normalizer(k) if key_normalizer else k
        if k_norm in normalized_datatype_definitions:
            err = TabKVSyntaxError(
                f"Duplicate normalized type definition '{k_norm}' "
                "in '#:T:'/'#:TYPES:' directive."
            )
            if error_collector is not None:
                error_collector(err)
            else:
                raise err
            continue
        normalized_datatype_definitions[k_norm] = v

    normalized_string_vars: dict[str, str] = {}
    common_variable_types: dict[str, str] = {}
    common_quoted_flags: dict[str, bool] = {}
    normalized_line_nums: dict[str, int] = {}

    for key, val_raw in raw_common_vars.items():
        common_quoted_flags[key] = raw_common_quoted.get(key, False)
        normalized_line_nums[key] = common_line_nums.get(key, 0)
        if key in raw_common_types:
            common_variable_types[key] = raw_common_types[key]
        normalized_string_vars[key] = str(val_raw)

    final_common_vars: dict[str, Any] = {}
    for key, val_string in normalized_string_vars.items():
        line_num = normalized_line_nums[key]
        try:
            substituted_value = _substitute_variables(
                val_string,
                normalized_string_vars,
                line_num=line_num,
                config=config,
                visited_vars=(key,),
            )
            final_common_vars[key] = _convert_type(
                substituted_value,
                common_variable_types.get(key),
                type_handlers,
                key,
                line_num,
                config,
                is_quoted=common_quoted_flags.get(key, False),
            )
        except TabKVError as e:
            if on_type_error and isinstance(e, TabKVTypeError):
                final_common_vars[key] = on_type_error(
                    e.value, e.expected_type, e.key, e.line_num
                )
            elif error_collector is not None:
                error_collector(e)
            else:
                raise

    return (
        normalized_string_vars,
        final_common_vars,
        normalized_column_names,
        normalized_column_types,
        normalized_datatype_definitions,
    )


def process_single_entry(
    entry_raw: dict[str, Any],
    inline_entry_types: dict[str, str],
    entry_quoted_flags: dict[str, bool],
    line_num: int,
    normalized_string_vars: dict[str, str],
    column_types: dict[str, str],
    datatype_definitions: dict[str, str],
    config: dict[str, Any],
) -> dict[str, Any]:
    """Substitutes variables and converts types for a single parsed entry."""
    type_handlers: dict[str, TypeHandler] = config["type_handlers"]
    key_normalizer: Callable[[str], str] | None = config["key_normalizer"]
    on_type_error = config["on_type_error"]

    entry_processed: dict[str, Any] = {}
    entry_scope: dict[str, str] = normalized_string_vars.copy()
    normalized_entry_string_values: dict[str, str] = {}
    entry_column_types: dict[str, str] = {}
    normalized_quoted_flags: dict[str, bool] = {}

    for key_raw, val_raw in entry_raw.items():
        key_normalized = key_normalizer(key_raw) if key_normalizer else key_raw
        normalized_entry_string_values[key_normalized] = str(val_raw)
        normalized_quoted_flags[key_normalized] = entry_quoted_flags.get(key_raw, False)

        if key_raw in inline_entry_types:
            entry_column_types[key_normalized] = inline_entry_types[key_raw]
        elif key_normalized in column_types:
            entry_column_types[key_normalized] = column_types[key_normalized]
        elif key_normalized in datatype_definitions:
            entry_column_types[key_normalized] = datatype_definitions[key_normalized]

    entry_scope.update(normalized_entry_string_values)

    for key_normalized, val_string in normalized_entry_string_values.items():
        try:
            substituted_value = _substitute_variables(
                val_string,
                entry_scope,
                line_num,
                config,
                visited_vars=(key_normalized,),
            )
            entry_processed[key_normalized] = _convert_type(
                substituted_value,
                entry_column_types.get(key_normalized),
                type_handlers,
                key_normalized,
                line_num,
                config,
                is_quoted=normalized_quoted_flags.get(key_normalized, False),
            )
        except TabKVError as e:
            if on_type_error and isinstance(e, TabKVTypeError):
                entry_processed[key_normalized] = on_type_error(
                    e.value, e.expected_type, e.key, e.line_num
                )
            else:
                raise

    return entry_processed


def _substitute_variables(
    value_string: str,
    scope_variables: dict[str, str],
    line_num: int,
    config: dict[str, Any],
    visited_vars: tuple[str, ...],
) -> str:
    """Recursively substitutes variables with backslash-parity escape semantics."""

    def replacer(match: re.Match[str]) -> str:
        slashes = match.group(1)
        token = match.group(2)
        referenced_variable = match.group(3)
        half = "\\" * (len(slashes) // 2)

        if len(slashes) % 2 == 1:
            return half + token

        if referenced_variable is None:
            return half + token

        if referenced_variable in visited_vars:
            path = " -> ".join((*visited_vars, referenced_variable))
            raise TabKVRefError(
                f"Circular reference detected for variable '{referenced_variable}'. "
                f"Path: {path}.",
                line_num,
            )

        if referenced_variable in scope_variables:
            return half + _substitute_variables(
                scope_variables[referenced_variable],
                scope_variables,
                line_num,
                config,
                (*visited_vars, referenced_variable),
            )

        if config["allow_undefined_vars"]:
            logger.warning(
                f"Line {line_num}: Undefined variable '{referenced_variable}' "
                "referenced. Preserving as is."
            )
            return half + token

        raise TabKVRefError(
            f"Undefined variable '{referenced_variable}' referenced. "
            "Set allow_undefined_vars=True to preserve.",
            line_num,
        )

    return _VAR_TOKEN_PATTERN.sub(replacer, value_string)


def _convert_type(
    value_string: str,
    target_type_string: str | None,
    type_handlers: dict[str, TypeHandler],
    key: str,
    line_num: int,
    config: dict[str, Any],
    *,
    is_quoted: bool = False,
) -> Any:
    """Converts a string value to the target type, handling `T?` nullable rules."""
    if not target_type_string:
        return value_string

    base_type, is_nullable = parse_type_spec(target_type_string)
    if is_nullable and not is_quoted and value_string in ("", "null"):
        return None

    handler = type_handlers.get(base_type)
    if not handler:
        raise TabKVTypeError(
            f"Unknown type '{target_type_string}' for key '{key}'.",
            line_num,
        )
    try:
        return handler(value_string, config)
    except (ValueError, TypeError) as e:
        raise TabKVTypeError(
            str(e),
            line_num,
            value=value_string,
            expected_type=target_type_string,
            key=key,
        ) from e
