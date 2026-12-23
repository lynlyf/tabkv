"""Offline runner demonstrating TabKV parsing with clean, readable output."""

import datetime
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import tabkv

EXAMPLES_DIR = Path(__file__).resolve().parent


def _format_cell(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (datetime.datetime, datetime.date, datetime.time)):
        return val.isoformat()
    if isinstance(val, (dict, list)):
        return json.dumps(val, ensure_ascii=False)
    return str(val)


def _print_section(title: str) -> None:
    print(f"\n== {title} ==")


def _print_common(common_vars: dict[str, Any]) -> None:
    if not common_vars:
        return
    pairs = ", ".join(f"{k}={_format_cell(v)}" for k, v in common_vars.items())
    print(f"header: {pairs}")


def _print_table(rows: list[dict[str, Any]], columns: list[str] | None = None) -> None:
    if not rows:
        print("(no rows)")
        return
    if columns is None:
        columns = list(dict.fromkeys(k for row in rows for k in row))

    formatted = [[_format_cell(row.get(col)) for col in columns] for row in rows]
    widths = [
        max(len(col), *(len(line[i]) for line in formatted))
        for i, col in enumerate(columns)
    ]

    header = " | ".join(col.ljust(widths[i]) for i, col in enumerate(columns))
    sep = "-+-".join("-" * w for w in widths)
    print(header)
    print(sep)
    for line in formatted:
        print(" | ".join(cell.ljust(widths[i]) for i, cell in enumerate(line)))


def _normalize_fdsnws_row(row: dict[str, Any]) -> dict[str, str]:
    """Adapts a typed TabKV row to FDSNWS wire values (None -> '--', ISO time)."""
    return {
        "net": row["net"],
        "sta": row["sta"],
        "loc": "--" if row["loc"] is None else row["loc"],
        "cha": row["cha"],
        "starttime": row["start"].strftime("%Y-%m-%dT%H:%M:%S"),
        "endtime": row["end"].strftime("%Y-%m-%dT%H:%M:%S"),
    }


def demo_parameter_sweep() -> None:
    path = EXAMPLES_DIR / "parameter_sweep.tkv"
    with path.open("r", encoding="utf-8") as fp:
        rows = list(tabkv.load_stream(fp))
    _print_section("parameter_sweep.tkv (streaming via load_stream)")
    _print_table(rows, ["run_id", "solver", "seed", "damping", "freq_hz", "out_dir"])


def demo_fdsnws_get() -> None:
    path = EXAMPLES_DIR / "fdsnws_requests.tkv"
    with path.open("r", encoding="utf-8") as fp:
        res = tabkv.load(fp)

    _print_section("fdsnws_requests.tkv (individual GET requests, offline mock)")
    base_url = res.common_vars["base_url"]
    nodata = res.common_vars["nodata"]
    for row in res.entries:
        params = {**_normalize_fdsnws_row(row), "nodata": str(nodata)}
        print(f"  GET {base_url}?{urlencode(params, safe=':?')}")


def demo_fdsnws_batch_post() -> None:
    path = EXAMPLES_DIR / "fdsnws_requests.tkv"
    with path.open("r", encoding="utf-8") as fp:
        res = tabkv.load(fp)

    _print_section("fdsnws_requests.tkv (POST batch body, offline mock)")
    print(f"  POST {res.common_vars['base_url']} (Content-Type: text/plain)")
    print(f"  nodata={res.common_vars['nodata']}")
    for row in res.entries:
        norm = _normalize_fdsnws_row(row)
        print(
            f"  {norm['net']} {norm['sta']} {norm['loc']} {norm['cha']} "
            f"{norm['starttime']} {norm['endtime']}"
        )


def demo_earthquake_catalog() -> None:
    path = EXAMPLES_DIR / "earthquake_catalog.tkv"
    with path.open("r", encoding="utf-8") as fp:
        res = tabkv.load(fp)

    _print_section("earthquake_catalog.tkv (columnar mode, synthetic)")
    _print_common(res.common_vars)
    cols = [name for name, _ in res.directives.column_definitions]
    _print_table(res.entries, cols)


def demo_cmt_solutions() -> None:
    path = EXAMPLES_DIR / "cmt_solutions.tkv"
    with path.open("r", encoding="utf-8") as fp:
        res = tabkv.load(fp)

    _print_section("cmt_solutions.tkv (KV mode with dict/list, synthetic)")
    _print_common(res.common_vars)
    summary_rows = [
        {
            "event_id": row["event_id"],
            "mw": row["mw"],
            "depth_km": row["depth_km"],
            "half_duration": row.get("half_duration"),
            "mrr": row["mt"]["mrr"],
            "nodal_planes": row["nodal_planes"],
        }
        for row in res.entries
    ]
    _print_table(summary_rows)


def main() -> None:
    demo_parameter_sweep()
    demo_fdsnws_get()
    demo_fdsnws_batch_post()
    demo_earthquake_catalog()
    demo_cmt_solutions()


if __name__ == "__main__":
    main()
