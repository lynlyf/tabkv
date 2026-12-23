import datetime
import json
from io import StringIO
from pathlib import Path

import pytest

import tabkv
from tabkv.cli import main as cli_main
from tabkv.errors import TabKVRefError, TabKVSyntaxError, TabKVTypeError


def test_columnar_mode_and_full_directive_names() -> None:
    content = """
    env = prod
    host = "${env}_server"

    #:DELIMITER: ,
    #:COLUMNS: id:int name:str age:int? active:bool
    #:---
    1, "Alice, Jr.", 30, true
    2, Bob, null, no
    3, "", , yes
    """
    res = tabkv.loads(content)
    assert res.common_vars == {"env": "prod", "host": "prod_server"}
    assert len(res) == 3
    assert res[0] == {"id": 1, "name": "Alice, Jr.", "age": 30, "active": True}
    assert res[1] == {"id": 2, "name": "Bob", "age": None, "active": False}
    assert res[2] == {"id": 3, "name": "", "age": None, "active": True}
    assert res.to_columnar() == {
        "id": [1, 2, 3],
        "name": ["Alice, Jr.", "Bob", ""],
        "age": [30, None, None],
        "active": [True, False, True],
    }


def test_nullable_vs_non_nullable_and_quoted_null() -> None:
    with pytest.raises(TabKVTypeError):
        tabkv.loads("#:D: ,\n#:C: a:int\n#:-\nnull\n")
    with pytest.raises(TabKVTypeError):
        tabkv.loads("#:D: ,\n#:C: a:int b:str\n#:-\n, ok\n")

    content = '#:D: ,\n#:C: a:str? b:str? c:str? d:str?\n#:-\nnull, , "", "null"\n'
    assert tabkv.loads(content).entries == [
        {"a": None, "b": None, "c": "", "d": "null"}
    ]

    res_non_null_str = tabkv.loads("#:D: ,\n#:C: a:str b:str\n#:-\nnull, \n")
    assert res_non_null_str.entries == [{"a": "null", "b": ""}]


def test_key_value_mode_with_types_and_inline_override() -> None:
    content = """
    port:int = 8080
    #:D: ,
    #:TYPES: id:int age:int
    #:-
    id=1, name="Alice, Jr.", age=30
    id=2, name='Bob', age:float=25.5
    """
    res = tabkv.loads(content)
    assert res.common_vars == {"port": 8080}
    assert res.entries == [
        {"id": 1, "name": "Alice, Jr.", "age": 30},
        {"id": 2, "name": "Bob", "age": 25.5},
    ]


def test_identifier_keys_and_record_isolation() -> None:
    content = """
    db_host = localhost
    db_port:int = 5432
    url = "postgres://${db_host}:${db_port}/app"
    #:D: ,
    #:-
    service=auth, endpoint="${db_host}:9000"
    service=worker, db_host=10.0.0.5, endpoint="${db_host}:9001"
    service=audit, endpoint="${db_host}:9002", raw="${db.host}"
    """
    res = tabkv.loads(content, allow_undefined_vars=False)
    assert res.common_vars["url"] == "postgres://localhost:5432/app"
    assert res.entries[0]["endpoint"] == "localhost:9000"
    assert res.entries[1]["endpoint"] == "10.0.0.5:9001"
    assert res.entries[2]["endpoint"] == "localhost:9002"
    assert res.entries[2]["raw"] == "${db.host}"

    for bad in ("db.host = 1\n#:-\n", "123id = 1\n#:-\n", "bad-key = 1\n#:-\n"):
        with pytest.raises(TabKVSyntaxError):
            tabkv.loads(bad)
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:C: db.host:str\n#:-\nlocalhost\n")


def test_directives_rules_and_partition_prefix() -> None:
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:C: a:int\n#:T: b:str\n#:-\n1\n")
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:T: b:str\n#:COLUMNS: a:int\n#:-\n1\n")
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:C: a:int\n#:C: b:str\n#:-\n1\n")
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:C: a:int a:str\n#:-\n1, x\n")

    for bad_d in ("#", "$", "=", '"', "'", '"a#b"', "a=b", '"#"', '"="', '"$"'):
        with pytest.raises(TabKVSyntaxError):
            tabkv.loads(f"#:D: {bad_d}\n#:-\n")

    assert tabkv.loads("#:D: ,  # comma\n#:-\n").directives.delimiter == ","
    assert tabkv.loads('#:D: "|"  # pipe\n#:-\n').directives.delimiter == "|"

    for sep in ("#:-", "#:--", "#:---", "#:-------- end"):
        res = tabkv.loads(f"env = dev\n#:C: id:int\n{sep}\n1\n2\n")
        assert res.common_vars == {"env": "dev"}
        assert res.entries == [{"id": 1}, {"id": 2}]

    for legacy in (
        "#:COL: a:int\n#:-\n1\n",
        "#:ENTRY: ---\n#:-\na=1\n",
        "#:I: >>>\n#:-\n>>> a=1\n",
        "#:ITEM: >>>\n#:-\n>>> a=1\n",
        "#::|:: a:int\n#:-\na=1\n",
        "a = 1\n#:===\nx = 1\n",
    ):
        with pytest.raises(TabKVSyntaxError):
            tabkv.loads(legacy)


def test_builtin_types_and_custom_handler_isolation() -> None:
    content = """
    tags:list = ["a", "b"]
    meta:dict = {"k": 1}
    #:D: |
    #:C: created:datetime day:date at:time
    #:---
    2026-12-05T10:30:00Z | 2026-12-05 | 14:25:30
    """
    res = tabkv.loads(content)
    assert res.common_vars["tags"] == ["a", "b"]
    assert res.common_vars["meta"] == {"k": 1}
    assert res.entries[0]["created"] == datetime.datetime(
        2026, 12, 5, 10, 30, tzinfo=datetime.timezone.utc
    )
    assert res.entries[0]["day"] == datetime.date(2026, 12, 5)
    assert res.entries[0]["at"] == datetime.time(14, 25, 30)

    p1 = tabkv.Parser()
    p1.register_type_handler("upper", lambda v, _: v.upper())
    res1 = p1.loads("foo:upper = bar\n#:T: x=upper\n#:-\nx=baz\n")
    assert res1.common_vars["foo"] == "BAR"
    assert res1.entries == [{"x": "BAZ"}]

    p2 = tabkv.Parser()
    with pytest.raises(TabKVTypeError):
        p2.loads("foo:upper = bar\n#:-\nx=1\n")

    res_common = p2.loads("port = 8080\n#:T: port=int\n#:-\nport=9090\n")
    assert res_common.common_vars == {"port": "8080"}
    assert res_common.entries == [{"port": 9090}]


def test_variable_errors_and_nesting_semantics() -> None:
    with pytest.raises(TabKVRefError) as exc_info:
        tabkv.loads('a = "${b}"\nb = "${a}"\n#:-\nx = 1\n')
    assert exc_info.value.code == "REF_ERROR"

    with pytest.raises(TabKVRefError):
        tabkv.loads('a = "${missing}"\n#:-\nx = 1\n')
    assert tabkv.loads(
        'a = "${missing}"\n#:-\nx = 1\n', allow_undefined_vars=True
    ).common_vars == {"a": "${missing}"}

    # Unknown directive and duplicate common var are rejected by default
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:UNKNOWN\na = 1\n#:-\n")
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("a = 1\na = 2\n#:-\n")
    assert tabkv.loads(
        "a = 1\na = 2\n#:-\n", allow_duplicate_vars=True
    ).common_vars == {"a": "2"}

    res = tabkv.loads('b = 1\nx = "${a_${b}}"\n#:-\n', allow_undefined_vars=False)
    assert res.common_vars == {"b": "1", "x": "${a_1}"}


def test_syntax_edge_cases_crlf_and_coerce_int() -> None:
    for bad in (
        "env prod\n",
        '"env" = prod\n#:-\nx = 1\n',
        "#:-\n=val\n",
        '#:-\na="foo"bar\n',
        '#:D: ,\n#:C: a:str\n#:-\n"unclosed\n',
        '#:D: ,\n#:-\na="unclosed\n',
        "#:D: ,\n#:-\nid=1, broken, name=Alice\n",
        "#:D: //\\s+//\n#:-\na=1\n",
    ):
        with pytest.raises(TabKVSyntaxError):
            tabkv.loads(bad)

    with pytest.raises(TabKVSyntaxError):
        tabkv.dumps([{"a": 1}], delimiter="\n")
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads(
            "bad key = 1\n#:-\nx = 1\n",
            key_normalizer=lambda k: k.replace(" ", "-"),
        )

    crlf = "env = prod\r\n#:C: id:int\r\n#:-\r\n1\r\n2\r\n"
    assert tabkv.load(StringIO(crlf)).entries == [{"id": 1}, {"id": 2}]
    assert list(tabkv.load_stream(StringIO(crlf))) == [
        {"env": "prod", "id": 1},
        {"env": "prod", "id": 2},
    ]

    with pytest.raises(TabKVTypeError):
        tabkv.loads("n:int = 3.7\n")
    assert tabkv.loads("n:int = 3.7\n", coerce_int=True).common_vars == {"n": 3}


def test_roundtrip_escapes_nullable_and_streaming() -> None:
    records = [
        {
            "env": "prod",
            "id": 1,
            "name": "null",
            "age": 30,
            "active": True,
            "tags": ["a", "b"],
            "note": "line1\n  line2",
            "expr": "price is ${amount}",
            "raw": r"keep \${literal}",
            "day": datetime.date(2026, 12, 14),
            "at": datetime.time(9, 15, 0),
        },
        {
            "env": "prod",
            "id": 2,
            "name": None,
            "age": None,
            "active": False,
            "tags": ["c"],
            "note": "",
            "expr": r"dir\${name}",
            "raw": r"dir\\${name}",
            "day": datetime.date(2026, 12, 15),
            "at": None,
        },
    ]
    tkv_text = tabkv.dumps(records, auto_common=True)
    parsed = tabkv.loads(tkv_text, allow_undefined_vars=False)
    assert parsed.common_vars == {"env": "prod"}
    assert parsed.to_records() == records

    kv_buf = StringIO()
    tabkv.dump(records, kv_buf, columnar=False, delimiter="|")
    assert tabkv.loads(kv_buf.getvalue(), allow_undefined_vars=False).entries == records


def test_cli_end_to_end_and_error_exit_codes(tmp_path: Path, capsys) -> None:
    json_file = tmp_path / "in.json"
    json_file.write_text(
        json.dumps([{"env": "prod", "id": 1}, {"env": "prod", "id": 2}]),
        encoding="utf-8",
    )
    assert cli_main(["to-tkv", str(json_file), "--auto-common"]) == 0
    tkv_file = tmp_path / "sample.tkv"
    tkv_file.write_text(capsys.readouterr().out, encoding="utf-8")

    assert cli_main(["check", str(tkv_file)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "ok": True,
        "common_vars": 1,
        "entries": 2,
    }

    lenient_file = tmp_path / "lenient.tkv"
    lenient_file.write_text("#:UNKNOWN\na = ${missing}\na = 2\n#:-\n", encoding="utf-8")
    assert cli_main(["check", str(lenient_file)]) == 1
    capsys.readouterr()
    assert cli_main(["check", str(lenient_file), "--lenient"]) == 0
    capsys.readouterr()

    assert cli_main(["schema", str(tkv_file)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "delimiter": ",",
        "columns": [{"name": "id", "type": "int"}],
        "types": {},
        "common_vars": ["env"],
    }

    assert cli_main(["to-json", str(tkv_file), "--format", "ndjson"]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert rows == [{"env": "prod", "id": 1}, {"env": "prod", "id": 2}]

    bad_file = tmp_path / "bad.tkv"
    bad_file.write_text("bad-key = 1\n#:-\n", encoding="utf-8")
    assert cli_main(["check", str(bad_file)]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "SYNTAX_ERROR"

    assert cli_main(["check", str(tmp_path / "missing.tkv")]) == 2
    assert json.loads(capsys.readouterr().err)["code"] == "IO_ERROR"

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{invalid", encoding="utf-8")
    assert cli_main(["to-tkv", str(bad_json)]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "JSON_ERROR"


def test_examples_run_cleanly() -> None:
    examples_dir = Path(__file__).resolve().parent.parent / "examples"
    for tkv_path in sorted(examples_dir.glob("*.tkv")):
        with tkv_path.open("r", encoding="utf-8") as fp:
            res = tabkv.Parser(
                allow_unknown_directive=False,
                allow_duplicate_vars=False,
                allow_undefined_vars=False,
            ).check(fp)
        assert res["ok"] is True


def test_agent_ergonomics_schema_check_all_and_hints(tmp_path: Path, capsys) -> None:
    # Comma hint on #:C: and #:T:
    with pytest.raises(TabKVSyntaxError) as exc_c:
        tabkv.loads("#:C: id:int, name:str\n#:-\n1, a\n")
    assert "space-separated" in str(exc_c.value)
    with pytest.raises(TabKVSyntaxError) as exc_t:
        tabkv.loads("#:T: id:int, age:int\n#:-\nid=1 age=2\n")
    assert "space-separated" in str(exc_t.value)

    # check --all collects multiple row errors in one pass
    multi_bad = tmp_path / "multi_bad.tkv"
    multi_bad.write_text(
        "#:D: ,\n#:C: id:int age:int\n#:-\n1, bad1\n2, 20\n3, bad2\n",
        encoding="utf-8",
    )
    assert cli_main(["check", str(multi_bad), "--all", "--max-errors", "1"]) == 1
    payload_one = json.loads(capsys.readouterr().err)
    assert [e["line"] for e in payload_one["errors"]] == [4]

    assert cli_main(["check", str(multi_bad), "--all"]) == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["ok"] is False
    assert [e["line"] for e in payload["errors"]] == [4, 6]


def test_audit_regressions(tmp_path: Path, capsys) -> None:
    # 1. TSV round-trip with escaped header delimiter and edge empty fields
    tsv_rows = [{"a": "x", "b": "y", "c": ""}, {"a": "", "b": "z", "c": "w"}]
    tsv_text = tabkv.dumps(tsv_rows, delimiter="\t")
    assert '#:D: "\\t"' in tsv_text
    assert "\t \t" not in tsv_text
    assert tabkv.loads(tsv_text).entries == tsv_rows

    raw_tsv = "#:D: \t\n#:C: a:str b:str c:str\n#:-\n\tmid\t\n"
    assert tabkv.loads(raw_tsv).entries == [{"a": "", "b": "mid", "c": ""}]

    # 2. datetime with timezone offset and space-separated Z
    dt_doc = (
        "#:D: |\n"
        "#:C: a:datetime b:datetime\n"
        "#:-\n"
        "2026-01-01 12:00:00+02:00 | 2026-01-01 12:00:00Z\n"
    )
    dt_row = tabkv.loads(dt_doc).entries[0]
    assert dt_row["a"].utcoffset() == datetime.timedelta(hours=2)
    assert dt_row["b"].utcoffset() == datetime.timedelta(0)

    # 3. Trailing characters after outer quote in columnar mode rejected
    for bad in (
        '#:D: ,\n#:C: a:str b:str\n#:-\n"x"y, z\n',
        '#:D: ,\n#:C: a:str\n#:-\n"foo"bar\n',
    ):
        with pytest.raises(TabKVSyntaxError):
            tabkv.loads(bad)

    # 4. bool rejected by Result.__getitem__
    res = tabkv.loads("#:C: id:int\n#:-\n1\n2\n")
    with pytest.raises(TypeError):
        _ = res[True]
    with pytest.raises(TypeError):
        _ = res[False]

    # 5. Common var type/ref errors report real line numbers (not 0)
    with pytest.raises(TabKVTypeError) as exc_cv:
        tabkv.loads("# comment\nport:int = bad\n#:-\n")
    assert exc_cv.value.line_num == 2

    with pytest.raises(TabKVRefError) as exc_ref:
        tabkv.loads("# comment\nx = ${missing}\n#:-\n")
    assert exc_ref.value.line_num == 2

    # 6. key_normalizer consistency across #:T: and duplicate common vars
    norm_doc = "#:T: ID:int\n#:-\nID=7\n"
    assert tabkv.loads(norm_doc, key_normalizer=str.lower).entries == [{"id": 7}]

    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("FOO = 1\nfoo = 2\n#:-\n", key_normalizer=str.lower)

    # Non-idempotent key_normalizer must not be applied twice to common vars
    prefix_res = tabkv.loads("foo = 1\n#:-\n", key_normalizer=lambda k: f"p_{k}")
    assert prefix_res.common_vars == {"p_foo": "1"}

    # 7. Deterministic circular reference path order
    with pytest.raises(TabKVRefError) as exc_cyc:
        tabkv.loads('a = "${b}"\nb = "${c}"\nc = "${a}"\n#:-\n')
    assert "Path: a -> b -> c -> a." in str(exc_cyc.value)

    # 8. check_all collects multiple header errors
    hdr_bad = tmp_path / "hdr_bad.tkv"
    hdr_bad.write_text("bad-a = 1\nbad-b = 2\n#:-\n", encoding="utf-8")
    with hdr_bad.open("r", encoding="utf-8") as fp:
        summary, errs = tabkv.Parser().check_all(fp)
    assert summary["ok"] is False
    assert [e["line"] for e in errs] == [1, 2]

    # 9. Duplicate #:D:, duplicate #:T: keys, quoted #:C:/#:T:, duplicate KV keys
    for bad in (
        "#:D: ,\n#:D: |\n#:-\n",
        "#:T: a:int a:str\n#:-\na=1\n",
        "#:T: a:int\n#:T: a:float\n#:-\na=1\n",
        '#:C: "id:int name:str"\n#:-\n1, x\n',
        '#:T: "id:int"\n#:-\nid=1\n',
        "#:D: ,\n#:-\na=1, a=2\n",
        "#:-\na=1 a=2\n",
    ):
        with pytest.raises(TabKVSyntaxError):
            tabkv.loads(bad)

    # 11. CLI rejects non-object JSON shapes for encode/suggest cleanly
    bad_shape = tmp_path / "bad_shape.json"
    bad_shape.write_text('{"entries": "not-a-list"}', encoding="utf-8")
    assert cli_main(["to-tkv", str(bad_shape)]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "TABKV_ERROR"

    # 12. to_json rejects NaN/Infinity (allow_nan=False)
    nan_res = tabkv.loads("#:C: x:float\n#:-\nnan\n")
    with pytest.raises(ValueError):
        nan_res.to_json()

    nan_file = tmp_path / "nan.tkv"
    nan_file.write_text("#:C: x:float\n#:-\nnan\n", encoding="utf-8")
    assert cli_main(["to-json", str(nan_file)]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "JSON_ERROR"

    # 13. on_error notifies exactly once and re-raises (never drops failed key)
    seen: list[Exception] = []
    p = tabkv.Parser(on_error=seen.append)
    with pytest.raises(TabKVTypeError):
        p.loads("#:D: ,\n#:C: id:int age:int\n#:-\n1, bad\n")
    assert len(seen) == 1

    # 17. register_type_handler rejects invalid type names
    with pytest.raises(ValueError):
        p.register_type_handler("int?", lambda v, _: v)
    with pytest.raises(ValueError):
        p.register_type_handler("bad-type", lambda v, _: v)


def test_bom_rejection_and_suggest_recommendations(tmp_path: Path, capsys) -> None:
    # UTF-8 BOM rejected strictly and reported cleanly by check_all
    bom_text = "\ufeffenv = prod\n#:-\n"
    with pytest.raises(TabKVSyntaxError) as exc_bom:
        tabkv.loads(bom_text)
    assert exc_bom.value.line_num == 1
    assert "BOM" in str(exc_bom.value)

    summary, errs = tabkv.Parser().check_all(StringIO("\ufeffbad-key = 1\n#:-\n"))
    assert summary["ok"] is False
    assert len(errs) == 2
    assert "BOM" in errs[0]["message"]
    assert errs[1]["line"] == 1

    # suggest_layout(): empty input
    assert tabkv.suggest_layout([]) == {
        "rows": 0,
        "delimiter": ",",
        "columnar": True,
        "common_vars": {},
        "kv_defaults": {},
        "schema": {},
        "notes": [],
    }

    # suggest_layout(): delimiter switch, common_vars, kv_defaults, nullable, sparse
    rows = [
        {
            "env": "prod",
            "timeout_s": 10,
            "note": "a, b",
            "tags": ["x"],
            "score": float("nan"),
            "opt1": 1,
        },
        {
            "env": "prod",
            "timeout_s": 10,
            "note": "c, d",
            "tags": ["y"],
            "score": 1.5,
            "opt2": 2,
        },
        {
            "env": "prod",
            "timeout_s": 10,
            "note": "e",
            "tags": ["z"],
            "score": 2.0,
            "opt3": 3,
        },
        {
            "env": "prod",
            "timeout_s": 30,
            "note": "f",
            "tags": ["w"],
            "score": None,
            "opt4": 4,
        },
    ]
    rec = tabkv.suggest_layout(rows)
    assert rec["rows"] == 4
    assert rec["delimiter"] == "|"
    assert rec["columnar"] is False
    assert rec["common_vars"] == {"env": "prod"}
    assert rec["kv_defaults"] == {"timeout_s": 10}
    assert rec["schema"]["score"] == "float?"
    assert "tags" not in rec["kv_defaults"]
    assert "score" not in rec["kv_defaults"]
    assert rec["notes"]

    # Does not mutate or re-suggest already provided common_vars
    rec_with_base = tabkv.suggest_layout(rows, common_vars={"env": "staging"})
    assert rec_with_base["common_vars"] == {}

    # CLI tabkv to-tkv --suggest
    json_in = tmp_path / "suggest_in.json"
    json_in.write_text(
        json.dumps(
            [
                {"env": "prod", "id": 1, "msg": "a, b"},
                {"env": "prod", "id": 2, "msg": "c, d"},
            ]
        ),
        encoding="utf-8",
    )
    assert cli_main(["to-tkv", str(json_in), "--suggest"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["delimiter"] == "|"
    assert payload["columnar"] is True
    assert payload["common_vars"] == {"env": "prod"}
    assert payload["schema"] == {"id": "int", "msg": "str"}


def test_deep_audit_regressions(tmp_path: Path, capsys) -> None:
    # P0 #1: quoted value followed by field under default whitespace delimiter
    ws_rows = [{"a": "hi there", "b": 1}, {"a": "bye", "b": 2}]
    assert tabkv.loads(tabkv.dumps(ws_rows, delimiter=" ")).entries == ws_rows

    # P0 #2: TSV row with empty first col and '#...' second col must not be dropped
    tsv_doc = "#:D: \t\n#:C: a:str b:str c:str\n#:-\n\t#tag\tval\n"
    assert tabkv.loads(tsv_doc).entries == [{"a": "", "b": "#tag", "c": "val"}]

    # P0 #3: delimiters with leading/trailing spaces round-trip cleanly
    for delim in ("  ", " , ", " | "):
        sample = [{"a": "x,y", "b": "z"}, {"a": "m", "b": "n"}]
        assert tabkv.loads(tabkv.dumps(sample, delimiter=delim)).entries == sample

    # P0 #4: key_normalizer aligns with Result.to_columnar()
    col_res = tabkv.loads(
        "#:C: ID:int NAME:str\n#:-\n1 Alice\n2 Bob\n",
        key_normalizer=str.lower,
    )
    assert col_res.to_columnar() == {"id": [1, 2], "name": ["Alice", "Bob"]}

    # P1 #5: CLI encode/suggest reject malformed JSON shapes with exit code 1
    bad_list = tmp_path / "bad_list.json"
    bad_list.write_text("[123]", encoding="utf-8")
    assert cli_main(["to-tkv", str(bad_list), "--suggest"]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "TABKV_ERROR"

    # P1 #6: CLI reports ENCODING_ERROR for non-UTF-8 .tkv files
    bad_utf8 = tmp_path / "bad_utf8.tkv"
    bad_utf8.write_bytes(b"\xff\xfe")
    assert cli_main(["to-json", str(bad_utf8)]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "ENCODING_ERROR"
    assert cli_main(["check", str(bad_utf8)]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "ENCODING_ERROR"

    # P1 #7: duplicate KV keys via inline :type or key_normalizer rejected
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:D: ,\n#:-\nid:int=1, id:str=2\n")
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:D: ,\n#:-\nID=1, id=2\n", key_normalizer=str.lower)

    # P1 #8: dangling colon rejected
    for bad in ("a: = 1\n#:-\n", "#:-\na:=1\n"):
        with pytest.raises(TabKVSyntaxError):
            tabkv.loads(bad)

    # P1 #9: escaped backslash parity before ${var}
    bs_res = tabkv.loads(
        "name = bob\n"
        'expanded = "dir\\\\${name}"\n'
        'literal = "dir\\${name}"\n'
        'both = "dir\\\\\\${name}"\n'
        "#:-\n"
    )
    assert bs_res.common_vars["expanded"] == r"dir\bob"
    assert bs_res.common_vars["literal"] == "dir${name}"
    assert bs_res.common_vars["both"] == r"dir\${name}"

    # P1 #10: Parser rejects unknown config kwargs
    with pytest.raises(TypeError):
        tabkv.Parser(allow_unknown_directives=True)

    # P1 #11: strict int / date / datetime formats
    for bad_type in (
        "d:datetime = 2026-01-01\n",
        "n:int = 1_000\n",
        "n:int = \u0662\n",
        "d:date = 2026-1-1\n",
    ):
        with pytest.raises(TabKVTypeError):
            tabkv.loads(bad_type)

    # P2 #13: DEFAULT_CONFIG is read-only
    mutable_cfg: dict = tabkv.DEFAULT_CONFIG  # ty: ignore[invalid-assignment]
    with pytest.raises(TypeError):
        mutable_cfg["coerce_int"] = True
    with pytest.raises(TypeError):
        tabkv.DEFAULT_CONFIG["type_handlers"]["foo"] = lambda v, _: v

    # P2 #14: suggest_layout validates common_vars keys and non-dict entries
    with pytest.raises(TabKVSyntaxError):
        tabkv.suggest_layout([{"a": 1}], common_vars={"bad-key": 2})
    with pytest.raises(TabKVSyntaxError):
        tabkv.dumps("not-entries")


def test_adversarial_audit_regressions(tmp_path: Path, capsys) -> None:
    # P0 #1: quoted values followed by delimiters with leading/trailing spaces
    for delim, val in (
        (" , ", "x , y"),
        (" | ", "x | y"),
        ("  ", "x  y"),
        (" , ", "null"),
        (" , ", ""),
    ):
        sample = [{"a": val, "b": 1}]
        assert tabkv.loads(tabkv.dumps(sample, delimiter=delim)).entries == sample

    # Also ensure non-delimiter trailing garbage is still rejected
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads('#:D: " , "\n#:C: a:str b:int\n#:-\n"x"y , 1\n')

    # P0 #2: coerce_int=True turns "inf" into TabKVTypeError (not OverflowError)
    with pytest.raises(TabKVTypeError):
        tabkv.loads("n:int = inf\n", coerce_int=True)

    # P1 #3: key_normalizer collisions in #:C: and #:T: rejected
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:C: ID:int id:str\n#:-\n1 foo\n", key_normalizer=str.lower)
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:T: ID:int id:str\n#:-\nID=1\n", key_normalizer=str.lower)

    # P1 #4: raw double-tab delimiter in header preserved
    assert tabkv.loads("#:D: \t\t\n#:C: a:str b:str\n#:-\nx\t\ty\n").entries == [
        {"a": "x", "b": "y"}
    ]

    # P1 #5: strict time format HH:MM[:SS[.ffffff]]
    for bad_time in ("12", "120000", "12:00Z", "T12:00:00"):
        with pytest.raises(TabKVTypeError):
            tabkv.loads(f"t:time = {bad_time}\n")
    assert tabkv.loads("t:time = 08:30\n").common_vars["t"] == datetime.time(8, 30)
    assert tabkv.loads("t:time = 08:30:45.123\n").common_vars["t"] == datetime.time(
        8, 30, 45, 123000
    )

    # P1 #6: suggest_layout picks delimiter after hoisting constant common_vars
    rec = tabkv.suggest_layout([{"env": "a, b", "id": 1}, {"env": "a, b", "id": 2}])
    assert rec["common_vars"] == {"env": "a, b"}
    assert rec["delimiter"] == ","

    # P2 #9: CLI rejects to-json --format ndjson --indent
    tkv_file = tmp_path / "ok.tkv"
    tkv_file.write_text("#:C: id:int\n#:-\n1\n", encoding="utf-8")
    assert (
        cli_main(["to-json", str(tkv_file), "--format", "ndjson", "--indent", "2"]) == 1
    )
    assert "indent" in json.loads(capsys.readouterr().err)["message"]

    # P2 #10: Result negative indexing
    res = tabkv.loads("#:C: id:int\n#:-\n1\n2\n")
    assert res[-1] == {"id": 2}
    assert res[-3] is None

    # Second-pass edge cases: strict float, <=6 frac digits, no 24:00 wrap, max_errors
    for bad in (
        "f:float = 1_000.5\n",
        "d:datetime = 2026-01-01 12:00:00.1234567\n",
        "t:time = 08:30:00.1234567\n",
        "t:time = 24:00:00\n",
    ):
        with pytest.raises(TabKVTypeError):
            tabkv.loads(bad)
    assert tabkv.loads("f:float = -1.5e-2\n").common_vars["f"] == -0.015
    assert cli_main(["check", str(tkv_file), "--all", "--max-errors", "-1"]) == 1
    assert "max-errors" in json.loads(capsys.readouterr().err)["message"]
    with pytest.raises(ValueError):
        tabkv.Parser().check_all(StringIO("#:-\n"), max_errors=-1)


def test_agent_context_economy_and_pipe_safety(tmp_path: Path, capsys) -> None:
    # check_all reports total error_count and truncated without hiding overflow
    many_bad = tmp_path / "many_bad.tkv"
    many_bad.write_text(
        "#:D: ,\n#:C: id:int age:int\n#:-\n1, b1\n2, b2\n3, b3\n",
        encoding="utf-8",
    )
    assert cli_main(["check", str(many_bad), "--all", "--max-errors", "1"]) == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["error_count"] == 3
    assert payload["truncated"] is True
    assert len(payload["errors"]) == 1
    # Compact TYPE_ERROR message avoids repeating key/value already in fields
    err = payload["errors"][0]
    assert err["key"] == "age"
    assert err["expected_type"] == "int"
    assert err["value"] == "b1"
    assert "Cannot convert" not in err["message"]

    # load/loads/to-json --limit stop early and save context
    sample = "#:C: id:int\n#:-\n1\n2\n3\n4\n"
    assert tabkv.loads(sample, limit=2).entries == [{"id": 1}, {"id": 2}]
    assert tabkv.load(StringIO(sample), limit=0).entries == []
    with pytest.raises(ValueError):
        tabkv.loads(sample, limit=-1)

    big = tmp_path / "big.tkv"
    big.write_text(sample, encoding="utf-8")
    assert cli_main(["to-json", str(big), "--limit", "2"]) == 0
    assert json.loads(capsys.readouterr().out)["entries"] == [{"id": 1}, {"id": 2}]
    assert cli_main(["to-json", str(big), "--format", "ndjson", "--limit", "2"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert [json.loads(x) for x in lines] == [{"id": 1}, {"id": 2}]
    assert cli_main(["to-json", str(big), "--limit", "-1"]) == 1
    assert "limit" in json.loads(capsys.readouterr().err)["message"]


def test_skill_package_is_self_contained() -> None:
    root = Path(__file__).resolve().parent.parent
    skill_dir = root / "skills" / "tabkv"
    skill_text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    assert "../" not in skill_text
    assert not (root / "docs").exists()
    for name in ("tabkv-spec.md", "python_api.md"):
        assert (skill_dir / "references" / name).is_file()


def test_body_directive_rejection_and_spaced_trailing_delim() -> None:
    # Non-partition #: lines inside the body must be rejected (and collected)
    with pytest.raises(TabKVSyntaxError):
        tabkv.loads("#:-\n#:UNKNOWN\na=1\n")
    summary, errs = tabkv.Parser().check_all(StringIO("#:-\n#:UNKNOWN\na=1\n"))
    assert summary["ok"] is False
    assert [e["line"] for e in errs] == [2]
    assert summary["entries"] == 1

    # Spaced delimiter trailing at EOL in KV mode preserves delimiter edge space
    assert tabkv.loads('#:D: " , "\n#:-\na=1 , b=2 , \n').entries == [
        {"a": "1", "b": "2"}
    ]
    # Spaced delimiter row with empty first col and '#tag' second col stays data
    assert tabkv.loads('#:D: " , "\n#:C: a:str b:str\n#:-\n , #tag\n').entries == [
        {"a": "", "b": "#tag"}
    ]
