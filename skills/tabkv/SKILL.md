---
name: tabkv
description: Reads, writes, validates, and converts TabKV (.tkv) files via CLI or Python API. Use for .tkv files, #:D:/#:C:/#:T:/#:- text, the tabkv package/CLI, or JSON<->TabKV conversion.
---

# TabKV (v0.1)

Plain-text format (`1 line = 1 record`, UTF-8 no BOM): shared `key[:type] = value` header, `#:-` partition, then columnar (`#:C:`) or free KV (`#:T:`) rows.

```tkv
base = https://api.example.invalid
#:D: ,
#:C: id:str score:float? url:str
#:---
r1, null, "${base}/${id}"
```

## CLI (Context-Safe Order)

```bash
tabkv schema <file|->                                # O(1) header/columns/types/common_vars
tabkv to-json <file|-> --format ndjson --limit 10    # preview (full|records|columnar|ndjson; pipe-safe)
tabkv check <file|-> --all                           # validate; emits error_count & truncated
tabkv to-tkv <data.json|-> --suggest                 # read-only layout hints (no auto-apply)
tabkv to-tkv <data.json|-> --auto-common             # JSON list or {common_vars,entries} -> .tkv
```

Exit codes: `0` ok, `1` syntax/type/ref/encoding/JSON error, `2` IO error. Fallback: `python -m tabkv` (or author directly from `references/tabkv-spec-v0.1.md` if uninstalled).

## Python API (Sync, Strict Default, UTF-8)

```python
import tabkv
with open(p, encoding="utf-8") as fp: res = tabkv.load(fp, limit=10)  # or loads(s, limit=10)
rows = tabkv.load_stream(fp, merge_common=True)        # O(1) entry memory iterator
out = tabkv.dumps(records, auto_common=True)           # or tabkv.dump(records, fp, ...)
hints = tabkv.suggest_layout(records)                  # read-only recommendations dict
summary, errs = tabkv.Parser().check_all(fp)           # summary: error_count, truncated
```

## Rules (No Exceptions)

- Keys: `[A-Za-z_][A-Za-z0-9_]*` (no dots). Directives `#:D:`/`#:C:`/`#:T:`: space-separated; `#:C:` and `#:T:` mutually exclusive; `#:D:`/`#:C:` single-use; no regex delimiters.
- Types: `str int float bool list dict date time datetime`; `?` = nullable (unquoted `null`/empty -> `null`; quoted `"null"`/`""` -> strings). Escape literal `${` as `\${` (even backslash count expands).

## Load References Only When Needed

- [tabkv-spec-v0.1.md](./references/tabkv-spec-v0.1.md): EBNF, exact temporal/numeric bounds, backslash parity, invalid counterexamples.
- [python_api.md](./references/python_api.md): `DEFAULT_CONFIG`, `Result` API, `key_normalizer`, custom handlers, `on_type_error`/`on_error`, CLI flags.
