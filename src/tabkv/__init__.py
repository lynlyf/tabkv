"""TabKV (Tabular Key-Value Format, v0.1) - zero-dependency Python parser & serializer.

Format (.tkv, UTF-8 without BOM, 1 physical line = 1 logical record):
  Header: common `key[:type] = value` vars + directives before `#:-` partition.
  Directives (case-insensitive, space-separated args):
    #:D: / #:DELIMITER: <literal>   (default whitespace; no #$="'\\n\\r or regex)
    #:C: / #:COLUMNS:   col[:t] ... (columnar mode; mutually exclusive with #:T:)
    #:T: / #:TYPES:     k:t ...     (free key-value mode defaults)
  Keys: [A-Za-z_][A-Za-z0-9_]* (no dots). Vars: ${key} (same header/row; \\${ literal).
  Types: str int float bool list dict date time datetime (append ? for nullable).

Python API (sync, strict by default):
  Read:  loads(s, limit=N) | load(fp, limit=N) | load_stream(fp, merge_common=True)
  Write: dumps(data, common_vars=None, delimiter=",", columnar=True, auto_common=False)
         dump(data, fp, ...) | suggest_layout(data) -> read-only layout hints dict
  Check: Parser(**cfg).check(fp) | .check_all(fp, max_errors=50) | .inspect_schema(fp)
CLI:     tabkv {check,schema,to-json,to-tkv} <path|->  (run `tabkv --help` for flags)
"""

from .core import DEFAULT_CONFIG, Parser, load, load_stream, loads
from .errors import TabKVError
from .result import Result
from .serializer import dump, dumps, suggest_layout

__version__ = "0.1.0"

__all__ = [
    "Parser",
    "Result",
    "TabKVError",
    "DEFAULT_CONFIG",
    "load_stream",
    "load",
    "loads",
    "dump",
    "dumps",
    "suggest_layout",
]
