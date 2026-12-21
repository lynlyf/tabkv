# TabKV Python API & CLI Reference

Reference for `tabkv` (Python >= 3.10, zero runtime dependencies, fully synchronous API). For the language-independent format specification, see [tabkv-spec-v0.1.md](./tabkv-spec-v0.1.md).

---

## 1. Module-Level Functions

Exported from top-level `tabkv` (`__all__`):

| Function | Signature | Return | Description |
| :--- | :--- | :--- | :--- |
| `loads` | `loads(s: str, *, limit: int \| None = None, **kwargs)` | `Result` | Parse a string (optional `limit` caps entries to save context). |
| `load` | `load(fp: IO[str], *, limit: int \| None = None, **kwargs)` | `Result` | Parse a text stream (with `limit`, stops reading after N entries). |
| `load_stream` | `load_stream(fp: IO[str], *, merge_common: bool = True, **kwargs)` | `Iterator[dict[str, Any]]` | O(1) entry-memory streaming reader; merges `common_vars` when `merge_common=True` (row keys take precedence). |
| `dumps` | `dumps(data, *, common_vars=None, delimiter=",", columnar=True, auto_common=False)` | `str` | Serialize a `Result` or iterable of `dict` entries to a `.tkv` string. |
| `dump` | `dump(data, fp: IO[str], *, common_vars=None, delimiter=",", columnar=True, auto_common=False)` | `None` | Same as `dumps`, writing to a text stream. |
| `suggest_layout` | `suggest_layout(data, *, common_vars=None)` | `dict[str, Any]` | **Read-only** layout advisor; never mutates input or auto-applies inside `dumps`/`dump`. |

### Serialization Boundaries
- `dumps` / `dump` / `suggest_layout` accept only a `Result` or an iterable of `dict` entries (no top-level scalars, `list[list]`, or bare `dict`); `common_vars` must be `None` or a `dict` whose keys satisfy identifier rules.
- `auto_common=True`: when entry count >= 2, hoists keys whose **type and value match across every row** and are absent from `common_vars`; existing `common_vars` defaults are never overwritten.
- Delimiters equal to `"\t"`, containing `\t`, or having leading/trailing spaces (e.g. `" , "`, `"  "`) are quoted in `#:D:` for lossless round-tripping.

### `suggest_layout(data, *, common_vars=None)` Output
```json
{
  "rows": 4,
  "delimiter": "|",
  "columnar": false,
  "common_vars": {"env": "prod"},
  "kv_defaults": {"timeout_s": 10},
  "schema": {"id": "int", "age": "int?"},
  "notes": ["..."]
}
```
- `delimiter`: chooses among `,`, `|`, `\t` with fewest quoting conflicts on non-hoisted rows (ties prefer `,`).
- `columnar`: `true` when average non-hoisted key coverage >= 80%, `false` for sparse/heterogeneous rows.
- `common_vars`: 100% constant keys not already in `common_vars` (eligible for `auto_common=True`).
- `kv_defaults`: advisory only (never auto-applied). Emitted when row count >= 3, key exists in all rows, and a hashable scalar mode covers >= 75% (and < 100%) of rows (`list`, `dict`, and `NaN` skipped).
- `schema`: merged type map for non-hoisted keys (including `?` nullable inference).

---

## 2. `Parser` Class

Use `Parser` to reuse configuration, register custom type handlers, or validate/inspect headers:

```python
parser = tabkv.Parser(**config)  # unknown config keys raise TypeError
```

Methods:
- `loads(s, *, limit=None) -> Result` / `load(fp, *, limit=None) -> Result` / `load_stream(fp, *, merge_common=True) -> Iterator[dict[str, Any]]`
- `inspect_schema(fp) -> dict[str, Any]`: reads only header/directives up to `#:-`, returning `{"delimiter", "columns", "types", "common_vars"}`.
- `check(fp) -> dict[str, Any]`: O(1) validation failing on first error; returns `{"ok": True, "common_vars": int, "entries": int}`.
- `check_all(fp, *, max_errors=50) -> tuple[dict[str, Any], list[dict[str, Any]]]`: single-pass collection of header and row errors (`0` = unlimited, negative raises `ValueError`); `summary` includes `error_count` and `truncated`.
- `register_type_handler(type_name: str, handler: Callable[[str, dict[str, Any]], Any]) -> None`: instance-scoped; `type_name` must satisfy identifier rules (no `?` or `-`).

---

## 3. Configuration (`DEFAULT_CONFIG`, Read-Only `MappingProxyType`)

| Key | Default | Semantics |
| :--- | :--- | :--- |
| `allow_unknown_directive` | `False` | Ignore unknown `#:...` directives with a warning when `True`. |
| `allow_duplicate_vars` | `False` | Allow duplicate header common vars (last wins) when `True`. |
| `allow_undefined_vars` | `False` | Preserve undefined `${var}` literals with a warning when `True`. |
| `coerce_int` | `False` | Allow truncating floats like `"3.7"` to `int(3)` when `True` (`inf` still raises `TabKVTypeError`). |
| `type_handlers` | Read-only copy of 9 built-in handlers | Maps base type name to `(raw_str, config) -> Any`. |
| `key_normalizer` | `None` | Optional `Callable[[str], str]` applied to common vars (before dedup, once only), `#:C:`, `#:T:`, and entry keys; normalized results must still satisfy identifier rules and remain unique. |
| `on_type_error` | `None` | Per-field fallback `fn(value, expected_type, key, line_num) -> Any`. |
| `on_error` | `None` | **Notification-only hook**: called with `TabKVError`, then the exception is re-raised (never swallows errors or drops keys). |

> Files starting with a UTF-8 BOM (`\ufeff`) raise `TabKVSyntaxError` on line 1 in strict mode; `check_all` records the error and continues validating subsequent content.

---

## 4. `Result` Object

- **Properties**: `common_vars: dict[str, Any]`, `entries: list[dict[str, Any]]`, `directives: Directives`
- **Exports**:
  - `to_records() -> list[dict[str, Any]]` (merges `common_vars`)
  - `to_columnar() -> dict[str, list[Any]]` (ordered by normalized `#:C:` columns or sorted keys)
  - `to_dict() -> dict[str, Any]` (deep copy of `{"common_vars", "entries"}`)
  - `to_json(indent: int | None = None) -> str` (temporal values as ISO-8601; `allow_nan=False`, raises `ValueError` on `NaN`/`Infinity`)
- **Access**:
  - `iter(res)`: yields `{**common_vars, **entry}` per row
  - `len(res)`: entry count
  - `res[int]` / `get_entry(index)`: deep copy of entry (supports negative indexing, does **not** merge `common_vars`); `bool` index raises `TypeError`
  - `res[str]` / `get(key, default=None)`: reads from `common_vars`

---

## 5. Error Hierarchy

| Exception | `code` | Typical Causes |
| :--- | :--- | :--- |
| `TabKVSyntaxError` | `SYNTAX_ERROR` | UTF-8 BOM, invalid/mutually exclusive/duplicate directives, invalid or duplicate keys, unterminated quotes, trailing chars after quotes, forbidden delimiters |
| `TabKVTypeError` | `TYPE_ERROR` | Unknown type, `null`/empty in non-nullable non-string field, conversion failure |
| `TabKVRefError` | `REF_ERROR` | Undefined variable (strict default) or circular reference (deterministic path `a -> b -> a`) |

Every `TabKVError` exposes `line_num`, `code`, and `to_dict() -> {"code", "line", "message"}`.

---

## 6. CLI

Entrypoint: `tabkv` (or `python -m tabkv`). All commands accept `-` for `stdin`.

| Command | Key Flags | Output |
| :--- | :--- | :--- |
| `tabkv check <input>` | `--all`, `--max-errors N` (default `50`, `0` = unlimited), `--lenient` | Summary JSON; failures written to `stderr` (includes `error_count` & `truncated`) |
| `tabkv schema <input>` | `--lenient` | Header-only schema summary JSON (O(1)) |
| `tabkv to-json <input>` | `--format full\|records\|columnar\|ndjson`, `--limit N`, `--indent N`, `--lenient` | `.tkv` -> JSON or NDJSON (`allow_nan=False`; `ndjson` forbids `--indent`; `--limit` stops early; `BrokenPipeError` silenced) |
| `tabkv to-tkv <input>` | `--delimiter D`, `--kv`, `--auto-common`, `--suggest` | JSON list or `{"common_vars","entries"}` -> `.tkv` (`--suggest` prints read-only layout JSON) |

Exit codes: `0` success, `1` syntax/type/ref/encoding/JSON error (including `ENCODING_ERROR` and `JSON_ERROR`), `2` IO error (`IO_ERROR`).
