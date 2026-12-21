"""Offline runner demonstrating TabKV parsing on simulated request manifests."""

from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import tabkv

EXAMPLES_DIR = Path(__file__).resolve().parent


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
        print("=== parameter_sweep.tkv (streaming via load_stream) ===")
        for job in tabkv.load_stream(fp):
            print(job)


def demo_fdsnws_get() -> None:
    path = EXAMPLES_DIR / "fdsnws_requests.tkv"
    with path.open("r", encoding="utf-8") as fp:
        res = tabkv.load(fp)

    print("\n=== fdsnws_requests.tkv (individual GET requests, no network call) ===")
    base_url = res.common_vars["base_url"]
    nodata = res.common_vars["nodata"]
    for row in res.entries:
        params = {**_normalize_fdsnws_row(row), "nodata": str(nodata)}
        print(f"GET {base_url}?{urlencode(params, safe=':?')}")


def demo_fdsnws_batch_post() -> None:
    path = EXAMPLES_DIR / "fdsnws_requests.tkv"
    with path.open("r", encoding="utf-8") as fp:
        res = tabkv.load(fp)

    print("\n=== fdsnws_requests.tkv (single POST batch body, no network call) ===")
    print(f"POST {res.common_vars['base_url']} (Content-Type: text/plain)")
    lines = [f"nodata={res.common_vars['nodata']}"]
    for row in res.entries:
        norm = _normalize_fdsnws_row(row)
        lines.append(
            f"{norm['net']} {norm['sta']} {norm['loc']} {norm['cha']} "
            f"{norm['starttime']} {norm['endtime']}"
        )
    print("\n".join(lines))


def demo_earthquake_catalog() -> None:
    path = EXAMPLES_DIR / "earthquake_catalog.tkv"
    with path.open("r", encoding="utf-8") as fp:
        res = tabkv.load(fp)

    print("\n=== earthquake_catalog.tkv (columnar mode, synthetic) ===")
    print(f"header: {res.common_vars}")
    for row in res.entries:
        print(row)


def demo_cmt_solutions() -> None:
    path = EXAMPLES_DIR / "cmt_solutions.tkv"
    with path.open("r", encoding="utf-8") as fp:
        res = tabkv.load(fp)

    print("\n=== cmt_solutions.tkv (KV mode with dict/list, synthetic) ===")
    print(f"header: {res.common_vars}")
    for row in res.entries:
        print(
            f"{row['event_id']} Mw={row['mw']} "
            f"mrr={row['mt']['mrr']} planes={row['nodal_planes']}"
        )


def main() -> None:
    demo_parameter_sweep()
    demo_fdsnws_get()
    demo_fdsnws_batch_post()
    demo_earthquake_catalog()
    demo_cmt_solutions()


if __name__ == "__main__":
    main()
