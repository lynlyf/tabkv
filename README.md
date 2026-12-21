# TabKV

Plain-text tabular key-value format (`.tkv`) with a shared variable header, `${var}` reuse, and typed flat records, plus a zero-dependency Python implementation.

[中文版](https://github.com/lynlyf/tabkv/blob/main/README.zh-CN.md) · [Spec (v0.1)](https://github.com/lynlyf/tabkv/blob/main/skills/tabkv/references/tabkv-spec-v0.1.md) · [Python API & CLI](https://github.com/lynlyf/tabkv/blob/main/skills/tabkv/references/python_api.md) · [Agent Skill](https://github.com/lynlyf/tabkv/blob/main/skills/tabkv/SKILL.md)

## Format Comparison

| Format | Shared Header / `${var}` | Explicit Types & `T?` | Typical Use |
| :--- | :---: | :---: | :--- |
| **TabKV** | Yes | Yes | Parameter sweeps, catalogs, batch request manifests |
| **CSV / TSV** | No | No (all strings) | Generic tabular exchange, spreadsheets, DataFrames |
| **JSONL / NDJSON** | No | Implicit (no schema) | High-volume logs, streaming pipelines |
| **JSON** | No | Implicit (no schema) | General APIs, nested data exchange |
| **YAML / TOML** | YAML anchors / No | Implicit | App configuration, infrastructure declarations |
| **Parquet / SQLite** | Table metadata | Yes | Large-scale analytics, persistent queries |

## Quick Start

```python
import io
import tabkv

text = """
agency = MOCK_NET
base_url = https://mock.example.invalid/events
#:D: ,
#:C: event_id:str origin_time:datetime mag:float mag_err:float? url:str
#:---
SIM_001, 2026-01-03T04:12:18Z, 5.2, 0.1, "${base_url}/${event_id}"
SIM_002, 2026-01-03T07:45:02Z, 4.1, null, "${base_url}/${event_id}"
"""

res = tabkv.loads(text)          # Use tabkv.load(fp, limit=N) for files
res.common_vars                  # {'agency': 'MOCK_NET', 'base_url': '...'}
res.to_records()                 # List of merged record dicts
res.to_columnar()                # Column-oriented dict of lists
res.to_json()                    # Strict JSON string (allow_nan=False)

tkv = tabkv.dumps(res.to_records(), auto_common=True)  # or tabkv.dump(data, fp)

# O(1) entry-memory streaming reader
rows = list(tabkv.load_stream(io.StringIO(text)))
```

`Parser` is strict by default (`allow_unknown_directive`, `allow_duplicate_vars`, `allow_undefined_vars`, `coerce_int` are all `False`). It also supports `key_normalizer`, `on_type_error` (per-field fallback), `on_error` (notification-only, re-raises), `register_type_handler(name, fn)`, `check(fp)`, `check_all(fp, max_errors=50)`, and `inspect_schema(fp)`.

## CLI

```bash
tabkv --help                                       # Directives, types, and key regex cheatsheet
tabkv check data.tkv --all --max-errors 0          # O(1) validation (default strict; add --lenient)
tabkv schema data.tkv                              # O(1) header-only schema summary
tabkv to-json data.tkv --format ndjson --limit 10  # .tkv -> JSON (full | records | columnar | ndjson)
tabkv to-tkv data.json --suggest                   # Read-only layout hints (delimiter/columnar/common)
tabkv to-tkv data.json --auto-common               # JSON list or {common_vars, entries} -> .tkv
```

All commands accept `-` for `stdin`. Exit codes: `0` ok, `1` syntax/type/ref/encoding/JSON error, `2` IO error. Errors are emitted as JSON on `stderr`.

## Error Codes

| Class / Source | `code` | Trigger |
| :--- | :--- | :--- |
| `TabKVSyntaxError` | `SYNTAX_ERROR` | UTF-8 BOM, invalid/conflicting/duplicate directives, invalid or duplicate keys, unterminated quotes, missing `=`, forbidden delimiters |
| `TabKVTypeError` | `TYPE_ERROR` | Unknown type, `null`/empty in non-nullable non-string field, conversion failure |
| `TabKVRefError` | `REF_ERROR` | Undefined variable (strict default) or circular reference |
| CLI | `ENCODING_ERROR` / `JSON_ERROR` / `IO_ERROR` | Invalid UTF-8 / JSON parse or serialize error / file IO error |

## Agent Usage

- **Self-contained skill package**: [skills/tabkv/SKILL.md](https://github.com/lynlyf/tabkv/blob/main/skills/tabkv/SKILL.md) bundles its own `references/` with no parent-repo paths, so it can be copied or symlinked standalone into any agent skills directory (e.g. `.agents/skills/tabkv`).
- **Without repo or skill**: run `tabkv --help` or `python -c "import tabkv; help(tabkv)"` for built-in syntax, API, and CLI cheatsheets.
- **Context-safe workflow**: run `tabkv schema <file>` first, preview with `tabkv to-json <file> --format ndjson --limit 10` (pipe-safe with `head`), and validate with `tabkv check <file> --all` (returns `error_count` and `truncated`).
