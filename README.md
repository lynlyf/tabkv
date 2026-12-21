# TabKV

Plain-text tabular key-value format (`.tkv`) that pairs a shared variable header with typed flat records (columnar or free key-value), plus a zero-dependency Python implementation and CLI.

[Website & Playground](https://lynlyf.github.io/tabkv/) · [Spec](https://github.com/lynlyf/tabkv/blob/main/skills/tabkv/references/tabkv-spec.md) · [Python API & CLI](https://github.com/lynlyf/tabkv/blob/main/skills/tabkv/references/python_api.md) · [Agent Skill](https://github.com/lynlyf/tabkv/blob/main/skills/tabkv/SKILL.md) · [Examples](https://github.com/lynlyf/tabkv/tree/main/examples)

## The Format

**Columnar mode** (`#:C:` / `#:COLUMNS:`):

```tkv
base_url = https://example.invalid/events
#:D: ,
#:C: id:str time:datetime mag:float err:float? url:str
#:---
e1, 2026-01-03T04:12:18Z, 5.2, 0.1, "${base_url}/${id}"
e2, 2026-01-03T07:45:02Z, 4.1, null, "${base_url}/${id}"
```

**Free key-value mode** (`#:T:` / `#:TYPES:`, mutually exclusive with `#:C:`):

```tkv
solver = wave2d
#:D: |
#:T: steps:int dt:float tags:list
#:---
run=r1 | steps=2000 | dt=0.001 | damping:float=0.02
run=r2 | steps=4000 | dt=0.0005 | tags='["gpu", "fp32"]'
```

Core rules: UTF-8 without BOM · `1 physical line = 1 logical record` · flat identifier keys (`[A-Za-z_][A-Za-z0-9_]*`) · 9 base types (`str int float bool list dict date time datetime`) + `?` nullable suffix.

## Install

Requires Python >= 3.10 (zero runtime dependencies):

```bash
uv add tabkv        # or: pip install tabkv
```

## Python

```python
import tabkv

with open("examples/earthquake_catalog.tkv", encoding="utf-8") as fp:
    res = tabkv.load(fp, limit=10)       # or tabkv.loads(text, limit=10)

res.common_vars                          # shared header dict
res.to_records()                         # merged dicts (common_vars + row)
res.to_columnar()                        # column-oriented dict of lists
res.to_json()                            # strict JSON (allow_nan=False)

tkv = tabkv.dumps(res.to_records(), auto_common=True)
with open("big.tkv", encoding="utf-8") as fp:
    rows = list(tabkv.load_stream(fp))   # O(1) entry memory
```

Full API (`Parser`, `DEFAULT_CONFIG`, `Result`, `suggest_layout`, custom type handlers, error codes): [python_api.md](https://github.com/lynlyf/tabkv/blob/main/skills/tabkv/references/python_api.md).

## CLI

```bash
tabkv schema data.tkv                              # O(1) header, columns, types, common_vars
tabkv to-json data.tkv --format ndjson --limit 10  # .tkv -> JSON (full|records|columnar|ndjson)
tabkv check data.tkv --all                         # validate (emits error_count & truncated)
tabkv to-tkv data.json --suggest                   # read-only layout hints
tabkv to-tkv data.json --auto-common > out.tkv     # JSON -> .tkv
```

Use `-` for `stdin`. Exit codes: `0` ok, `1` data/encoding/JSON error, `2` IO error (JSON on `stderr`).

## Why TabKV?

| Format | Shared Header / `${var}` | Explicit Types & `T?` | Typical Use |
| :--- | :---: | :---: | :--- |
| **TabKV** | Yes | Yes | Parameter sweeps, catalogs, batch request manifests |
| **CSV / TSV** | No | No (all strings) | Generic tabular exchange, spreadsheets |
| **JSONL / NDJSON** | No | Implicit (no schema) | High-volume logs, streaming pipelines |
| **JSON** | No | Implicit (no schema) | General APIs, nested data exchange |
| **YAML / TOML** | YAML anchors / No | Implicit | App configuration, infrastructure |
| **Parquet / SQLite** | Table metadata | Yes | Large-scale analytics, queries |

## For AI Agents

- **Self-contained skill**: copy or symlink [skills/tabkv/](https://github.com/lynlyf/tabkv/tree/main/skills/tabkv) into your agent skills directory (no parent-repo paths).
- **Without the repo or skill**: run `tabkv --help` or `python -c "import tabkv; help(tabkv)"` for built-in syntax, API, and CLI cheatsheets.
- **Context-safe workflow**: `schema` first -> `to-json --format ndjson --limit 10` -> `check --all`.
