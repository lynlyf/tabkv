# Examples

Offline synthetic `.tkv` examples (no real events or network requests).

| File | Mode | Features Shown |
| :--- | :--- | :--- |
| `earthquake_catalog.tkv` | Columnar (`#:COLUMNS:`) | Shared header, `datetime`, nullable `float?` (`null` and empty cell) |
| `cmt_solutions.tkv` | Free KV (`#:TYPES:`) | Pipe delimiter, `dict` and `list` JSON values, optional fields |
| `fdsnws_requests.tkv` | Columnar (`#:COLUMNS:`) | `${start_time}` / `${end_time}` reuse, `null` -> `--` GET/POST adaptation |
| `parameter_sweep.tkv` | Columnar (`#:COLUMNS:`) | Shared solver parameters, `${out_root}/${run_id}` interpolation |

```bash
tabkv check examples/*.tkv
python examples/run_examples.py
```
