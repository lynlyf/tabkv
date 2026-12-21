"""Command-line interface for validating, inspecting, and converting TabKV files."""

import argparse
import json
import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from itertools import islice
from pathlib import Path
from typing import IO, Any

from .core import DEFAULT_MAX_ERRORS, Parser
from .errors import TabKVError
from .result import json_default


def _silence_broken_pipe() -> int:
    # Redirect stdout to devnull so interpreter shutdown skips flush errors.
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, sys.stdout.fileno())
    os.close(devnull)
    return 0


def _emit_error(err: dict[str, Any], code: int) -> int:
    print(json.dumps(err, ensure_ascii=False), file=sys.stderr)
    return code


@contextmanager
def _open_input(path_arg: str) -> Generator[IO[str]]:
    if path_arg == "-":
        yield sys.stdin
    else:
        with Path(path_arg).open("r", encoding="utf-8") as fp:
            yield fp


def _unpack_json_input(
    raw: Any, cmd: str
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    if isinstance(raw, dict) and "entries" in raw:
        entries = raw["entries"]
        common_vars = raw.get("common_vars")
        if common_vars is not None and not isinstance(common_vars, dict):
            raise TabKVError(f"'common_vars' for '{cmd}' must be a JSON object.")
    elif isinstance(raw, list):
        entries, common_vars = raw, None
    else:
        raise TabKVError(
            f"JSON input for '{cmd}' must be a list of objects "
            "or {'common_vars', 'entries'}."
        )
    if not isinstance(entries, list) or not all(
        isinstance(item, dict) for item in entries
    ):
        raise TabKVError(f"'entries' for '{cmd}' must be a JSON list of objects.")
    return entries, common_vars


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for validating, inspecting, and converting TabKV documents."""
    parser = argparse.ArgumentParser(
        prog="tabkv",
        description=(
            "Validate, inspect, and convert TabKV (Tabular Key-Value Format) documents."
        ),
        epilog=(
            "Directives: #:D:/#:DELIMITER:, #:C:/#:COLUMNS:, #:T:/#:TYPES: "
            "(C and T are mutually exclusive; space-separated), #:- partition.\n"
            "Types: str int float bool list dict date time datetime "
            "(append ? for nullable).\n"
            "Keys: [A-Za-z_][A-Za-z0-9_]* (no dots). Use '-' for stdin."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd in ("to-json", "to-tkv", "check", "schema"):
        p = sub.add_parser(cmd)
        p.add_argument("input", help="Path to input file, or '-' for stdin")
        if cmd in ("to-json", "check", "schema"):
            p.add_argument(
                "--lenient",
                action="store_true",
                help="Allow unknown directives, duplicate vars, and undefined vars",
            )
        if cmd == "to-json":
            p.add_argument(
                "--format",
                choices=("full", "records", "columnar", "ndjson"),
                default="full",
                help="JSON output structure (ndjson streams with O(1) memory)",
            )
            p.add_argument("--indent", type=int, default=None, help="JSON indent")
            p.add_argument(
                "--limit",
                type=int,
                default=None,
                help="Stop after reading at most N entries (context-safe preview)",
            )
        if cmd == "check":
            p.add_argument(
                "--all",
                action="store_true",
                help="Collect multiple errors in one pass",
            )
            p.add_argument(
                "--max-errors",
                type=int,
                default=DEFAULT_MAX_ERRORS,
                help=(
                    f"Max errors for --all (default: {DEFAULT_MAX_ERRORS}; 0=unlimited)"
                ),
            )
        if cmd == "to-tkv":
            p.add_argument(
                "--delimiter", default=",", help="Field delimiter (default: ,)"
            )
            p.add_argument(
                "--kv",
                action="store_true",
                help="Emit key-value rows instead of unified columnar mode",
            )
            p.add_argument(
                "--auto-common",
                action="store_true",
                help="Hoist identical fields across rows into common_vars",
            )
            p.add_argument(
                "--suggest",
                action="store_true",
                help="Print read-only layout recommendations as JSON instead of .tkv",
            )

    args = parser.parse_args(argv)
    if args.command == "to-tkv":
        from .serializer import dumps, suggest_layout

        try:
            with _open_input(args.input) as fp:
                raw = json.load(fp)
            entries, common_vars = _unpack_json_input(raw, args.command)
            if args.suggest:
                print(
                    json.dumps(
                        suggest_layout(entries, common_vars=common_vars),
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                )
                return 0
            out = dumps(
                entries,
                common_vars=common_vars,
                delimiter=args.delimiter,
                columnar=not args.kv,
                auto_common=args.auto_common,
            )
            print(out, end="")
            return 0
        except UnicodeDecodeError as e:
            return _emit_error(
                {"code": "ENCODING_ERROR", "line": None, "message": str(e)}, 1
            )
        except (json.JSONDecodeError, TabKVError, ValueError) as e:
            err = (
                e.to_dict()
                if isinstance(e, TabKVError)
                else {"code": "JSON_ERROR", "line": None, "message": str(e)}
            )
            return _emit_error(err, 1)
        except BrokenPipeError:
            return _silence_broken_pipe()
        except OSError as e:
            return _emit_error({"code": "IO_ERROR", "line": None, "message": str(e)}, 2)

    parser_opts = (
        {
            "allow_unknown_directive": True,
            "allow_duplicate_vars": True,
            "allow_undefined_vars": True,
        }
        if args.lenient
        else {}
    )
    tkv_parser = Parser(**parser_opts)

    try:
        with _open_input(args.input) as fp:
            if args.command == "schema":
                print(json.dumps(tkv_parser.inspect_schema(fp), ensure_ascii=False))
                return 0

            if args.command == "to-json":
                if args.limit is not None and args.limit < 0:
                    raise TabKVError("--limit must be >= 0.")
                if args.format == "ndjson":
                    if args.indent is not None:
                        raise TabKVError(
                            "--indent cannot be used with --format ndjson."
                        )
                    stream = tkv_parser.load_stream(fp)
                    if args.limit is not None:
                        stream = islice(stream, args.limit)
                    for record in stream:
                        print(
                            json.dumps(
                                record,
                                ensure_ascii=False,
                                allow_nan=False,
                                default=json_default,
                            )
                        )
                    return 0

            if args.command == "check":
                if args.all:
                    if args.max_errors < 0:
                        raise TabKVError("--max-errors must be >= 0 (0=unlimited).")
                    summary, errors = tkv_parser.check_all(
                        fp, max_errors=args.max_errors
                    )
                    if errors:
                        return _emit_error(
                            {
                                "ok": False,
                                "error_count": summary["error_count"],
                                "truncated": summary["truncated"],
                                "errors": errors,
                            },
                            1,
                        )
                    print(json.dumps(summary, ensure_ascii=False))
                    return 0
                print(json.dumps(tkv_parser.check(fp), ensure_ascii=False))
                return 0

            res = tkv_parser.load(fp, limit=args.limit)
    except TabKVError as e:
        return _emit_error(e.to_dict(), 1)
    except UnicodeDecodeError as e:
        return _emit_error(
            {"code": "ENCODING_ERROR", "line": None, "message": str(e)}, 1
        )
    except ValueError as e:
        return _emit_error({"code": "JSON_ERROR", "line": None, "message": str(e)}, 1)
    except BrokenPipeError:
        return _silence_broken_pipe()
    except OSError as e:
        return _emit_error({"code": "IO_ERROR", "line": None, "message": str(e)}, 2)

    payload: Any = (
        res.to_records()
        if args.format == "records"
        else (res.to_columnar() if args.format == "columnar" else res.to_dict())
    )
    try:
        rendered = json.dumps(
            payload,
            ensure_ascii=False,
            indent=args.indent,
            allow_nan=False,
            default=json_default,
        )
    except ValueError as e:
        return _emit_error({"code": "JSON_ERROR", "line": None, "message": str(e)}, 1)
    try:
        print(rendered)
    except BrokenPipeError:
        return _silence_broken_pipe()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
