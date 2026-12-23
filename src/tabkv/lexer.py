"""Low-level tokenization, quoting, escaping, and identifier validation helpers."""

import re

from .errors import TabKVSyntaxError

KEY_REGEX = r"[A-Za-z_][A-Za-z0-9_]*"
KEY_PATTERN = re.compile(rf"^{KEY_REGEX}$")
TYPE_SPEC_PATTERN = re.compile(rf"^{KEY_REGEX}\??$")
_WS_PATTERN = re.compile(r"[ \t]+")

_ESCAPE_MAP = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "\\": "\\",
    '"': '"',
    "'": "'",
}

FORBIDDEN_DELIMITER_CHARS = "#$=\"'\n\r"


def is_valid_delimiter(delimiter: str) -> bool:
    """Validates a TabKV literal field delimiter."""
    return bool(delimiter) and not any(
        ch in FORBIDDEN_DELIMITER_CHARS for ch in delimiter
    )


def is_valid_key(key: str) -> bool:
    """Validates a TabKV identifier key (ASCII letters, digits, underscore)."""
    return bool(KEY_PATTERN.match(key))


def is_valid_type_spec(type_spec: str) -> bool:
    """Validates a TabKV type name with optional nullable `?` suffix."""
    return bool(TYPE_SPEC_PATTERN.match(type_spec))


def split_key_type(raw_key: str, line_num: int | None = None) -> tuple[str, str | None]:
    """Splits an optional inline type hint `key:type` into `(key, type_name)`."""
    if ":" not in raw_key:
        return raw_key, None
    key_part, type_part = raw_key.rsplit(":", 1)
    key_part = key_part.strip()
    type_part = type_part.strip()
    if not type_part:
        raise TabKVSyntaxError(
            f"Missing type name after ':' in {raw_key!r}.",
            line_num,
        )
    return key_part, type_part


def _consume_backslash_run(s: str, i: int) -> tuple[str, int] | None:
    """Preserves backslash runs immediately preceding `${` for var-ref parity."""
    n = len(s)
    j = i
    while j < n and s[j] == "\\":
        j += 1
    if j - i >= 2 and s.startswith("${", j):
        return s[i:j], j
    return None


def _read_quoted_token(
    s: str, start: int, line_num: int | None = None
) -> tuple[str, int]:
    """Reads a quoted string starting at `start`; returns `(decoded, next_pos)`."""
    quote = s[start]
    buf: list[str] = []
    i = start + 1
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\":
            if (run := _consume_backslash_run(s, i)) is not None:
                text, i = run
                buf.append(text)
                continue
            if i + 1 < n and s[i + 1] in _ESCAPE_MAP:
                buf.append(_ESCAPE_MAP[s[i + 1]])
                i += 2
                continue
        if ch == quote:
            return "".join(buf), i + 1
        buf.append(ch)
        i += 1
    raise TabKVSyntaxError("Unterminated quoted string.", line_num)


def decode_value(raw_value: str, line_num: int | None = None) -> tuple[str, bool]:
    """Decodes a single trimmed value token into `(text, is_quoted)`."""
    s = raw_value.strip()
    if not s:
        return "", False
    if s[0] not in ('"', "'"):
        return s, False

    decoded, end = _read_quoted_token(s, 0, line_num=line_num)
    trailing = s[end:].strip()
    if trailing:
        raise TabKVSyntaxError(
            f"Unexpected trailing characters after quoted value: {trailing!r}.",
            line_num,
        )
    return decoded, True


def _find_delimiter_span(s: str, pos: int, delimiter: str | None) -> int | None:
    """Returns end index of literal or whitespace delimiter at `pos`, or None."""
    if delimiter is None or delimiter == " ":
        m = _WS_PATTERN.match(s, pos)
        return m.end() if m else None
    if s.startswith(delimiter, pos):
        return pos + len(delimiter)
    return None


def strip_for_delimiter(s: str, delimiter: str | None) -> str:
    """Trims outer whitespace without stripping characters needed by `delimiter`."""
    if not s.strip():
        return ""
    if delimiter == "\t":
        return s.strip(" ")
    if delimiter is not None and delimiter != delimiter.strip():
        return s
    return s.strip()


def split_fields_with_quotes(
    s: str,
    delimiter: str | None = None,
    line_num: int | None = None,
) -> list[tuple[str, bool]]:
    """Splits a record into `(value, is_quoted)` pairs, respecting quotes."""
    s = strip_for_delimiter(s, delimiter)
    if not s:
        return []

    fields: list[tuple[str, bool]] = []
    buf: list[str] = []
    quote: str | None = None
    strip_outer_quote = False
    field_was_quoted = False
    i = 0
    n = len(s)

    while i < n:
        ch = s[i]
        if quote is not None:
            if ch == "\\":
                if strip_outer_quote and (
                    (run := _consume_backslash_run(s, i)) is not None
                ):
                    text, i = run
                    buf.append(text)
                    continue
                if i + 1 < n and s[i + 1] in _ESCAPE_MAP:
                    if strip_outer_quote:
                        buf.append(_ESCAPE_MAP[s[i + 1]])
                    else:
                        buf.append(ch)
                        buf.append(s[i + 1])
                    i += 2
                    continue
            if ch == quote:
                if not strip_outer_quote:
                    buf.append(ch)
                quote = None
                i += 1
                if strip_outer_quote:
                    strip_outer_quote = False
                    if _find_delimiter_span(s, i, delimiter) is None:
                        if delimiter not in (None, " ") and not delimiter.startswith(
                            " "
                        ):
                            while i < n and s[i] in (" ", "\t"):
                                if delimiter == "\t" and s[i] == "\t":
                                    break
                                i += 1
                        if i < n and _find_delimiter_span(s, i, delimiter) is None:
                            raise TabKVSyntaxError(
                                f"Unexpected trailing characters after quote "
                                f"near {s[i:]!r}.",
                                line_num,
                            )
                continue
            buf.append(ch)
            i += 1
            continue

        if ch in ('"', "'"):
            quote = ch
            if not "".join(buf).strip():
                strip_outer_quote = True
                field_was_quoted = True
                buf.clear()
            else:
                strip_outer_quote = False
                buf.append(ch)
            i += 1
            continue

        delim_end = _find_delimiter_span(s, i, delimiter)
        if delim_end is not None:
            val = "".join(buf) if field_was_quoted else "".join(buf).strip()
            fields.append((val, field_was_quoted))
            buf.clear()
            field_was_quoted = False
            i = delim_end
            continue

        buf.append(ch)
        i += 1

    if quote is not None:
        raise TabKVSyntaxError("Unterminated quoted string.", line_num)

    val = "".join(buf) if field_was_quoted else "".join(buf).strip()
    fields.append((val, field_was_quoted))
    return fields


def parse_assignments_with_quotes(
    s: str,
    delimiter: str | None = " ",
    line_num: int | None = None,
) -> dict[str, tuple[str, bool]]:
    """Parses `key=value` pairs into `{key: (value, is_quoted)}`."""
    s = strip_for_delimiter(s, delimiter)
    if not s:
        return {}

    if delimiter not in (None, " "):
        parsed: dict[str, tuple[str, bool]] = {}
        for field, _ in split_fields_with_quotes(s, delimiter, line_num=line_num):
            if not field:
                continue
            if "=" not in field:
                raise TabKVSyntaxError(
                    f"Expected 'key=value' assignment, got {field!r}.",
                    line_num,
                )
            k, v = field.split("=", 1)
            key = k.strip()
            if not key:
                raise TabKVSyntaxError("Empty key in assignment.", line_num)
            if key in parsed:
                raise TabKVSyntaxError(
                    f"Duplicate key '{key}' in entry.",
                    line_num,
                )
            parsed[key] = decode_value(v, line_num=line_num)
        return parsed

    parsed = {}
    i = 0
    n = len(s)
    while i < n:
        while i < n and s[i].isspace():
            i += 1
        if i >= n:
            break

        eq_pos = s.find("=", i)
        if eq_pos == -1:
            raise TabKVSyntaxError(
                f"Expected 'key=value' assignment near {s[i:]!r}.",
                line_num,
            )
        key = s[i:eq_pos].strip()
        i = eq_pos + 1

        while i < n and s[i].isspace():
            i += 1

        if i < n and s[i] in ('"', "'"):
            value, i = _read_quoted_token(s, i, line_num=line_num)
            if i < n and not s[i].isspace():
                raise TabKVSyntaxError(
                    f"Unexpected trailing characters after quote near {s[i:]!r}.",
                    line_num,
                )
            is_quoted = True
        else:
            start = i
            while i < n and not s[i].isspace():
                i += 1
            value, is_quoted = s[start:i], False

        if not key:
            raise TabKVSyntaxError("Empty key in assignment.", line_num)
        if key in parsed:
            raise TabKVSyntaxError(f"Duplicate key '{key}' in entry.", line_num)
        parsed[key] = (value, is_quoted)

    return parsed
