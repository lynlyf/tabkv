# TabKV Specification (v0.1)

TabKV (Tabular Key-Value Format) is a UTF-8 plain-text structured data format (`.tkv`) that combines a shared variable header with flat batch records (columnar or free key-value mode) in one file, enforcing **1 physical line = 1 logical record**.

---

## 1. Quick Overview (Two Minimal Valid Examples)

### 1.1 Columnar Mode (`#:C:` / `#:COLUMNS:`)
```tkv
# Common variables (inline :type supported)
env = prod
db_host = 10.0.0.1
endpoint = "${db_host}:5432"

#:DELIMITER: ,
#:COLUMNS: id:int name:str age:int? active:bool
#:---
1, "Alice, Jr.", 30, true
2, Bob, null, false
3, "", , yes
```

### 1.2 Free Key-Value Mode (optional `#:T:` / `#:TYPES:`)
```tkv
base_url = "https://api.example.com"
#:D: ,
#:T: id:int score:float
#:-
id=1, score=9.5, url="${base_url}/a"
id=2, score:int=10, url="${base_url}/b"
```

---

## 2. Grammar (Quick-Reference EBNF)

> Note: This grammar is a human/agent-readable skeleton (not direct parser-generator input). `dir_keyword` is case-insensitive; `delimiter` comes from `#:D:` / `#:DELIMITER:` (default `[ \t]+`); whether entry lines parse as `columnar_row` or `kv_row` depends on whether `#:C:` / `#:COLUMNS:` appeared in the header (context-sensitive).

```ebnf
document         = header , [ partition , body , [ partition , { any_line } ] ] ;
header           = { directive | common_assign | blank_or_comment } ;
body             = { entry_line | blank_or_comment } ;
partition        = "#:-" , { char_no_eol } , EOL ;

directive        = "#:" , dir_keyword , [ ws , dir_args ] , [ "#" , comment ] , EOL ;
dir_keyword      = ( "D" | "DELIMITER" | "C" | "COLUMNS" | "T" | "TYPES" ) , ":" ;
dir_args         = ? directive-specific arguments (see Section 4) ? ;

common_assign    = key , [ ":" , type_spec ] , [ ws ] , "=" , [ ws ] , value , EOL ;
entry_line       = columnar_row | kv_row ;
columnar_row     = value , { delimiter , value } , EOL ;
kv_row           = kv_pair , { delimiter , kv_pair } , EOL ;
kv_pair          = key , [ ":" , type_spec ] , [ ws ] , "=" , [ ws ] , value ;

key              = ( ALPHA | "_" ) , { ALPHA | DIGIT | "_" } ;
type_spec        = key , [ "?" ] ;

value            = quoted_str | unquoted_val ;
quoted_str       = '"' , { escaped_seq | ? any char except '"' and '\' ? } , '"'
                 | "'" , { escaped_seq | ? any char except "'" and '\' ? } , "'" ;
escaped_seq      = "\" , ( "\" | '"' | "'" | "n" | "r" | "t" ) | "\${" ;
unquoted_val     = ? trimmed chars up to delimiter or EOL ? ;

blank_or_comment = [ ws ] , ( EOL | "#" , comment , EOL ) ;
comment          = { char_no_eol } ;
any_line         = { char_no_eol } , EOL ;
char_no_eol      = ? any Unicode scalar value except CR and LF ? ;
EOL              = "\r\n" | "\n" ;
ALPHA            = "A".."Z" | "a".."z" ;
DIGIT            = "0".."9" ;
ws               = { " " | "\t" } ;
```

---

## 3. Document Structure & Boundaries
1. **Encoding and line endings**: UTF-8 without BOM; invalid byte sequences must fail. Both LF (`\n`) and CRLF (`\r\n`) are supported.
2. **Comments and blank lines**: Lines starting with `#` (and not `#:`) are ignored as comments; whitespace-only lines are ignored. Inline `# comment` stripping applies **only** to directive lines (common variable lines and entry values keep `#` literally, e.g. `a = 1 # note` parses as `"1 # note"`). Non-partition `#:` lines inside the body are invalid.
3. **Partition marker `#:-`**:
   - Any line starting with `#:-` is a partition marker (`#:-`, `#:---`, `#:----------`, etc.; trailing chars ignored; `#:---` recommended in examples);
   - Everything before the first partition is the **header** (directives + `key[:type] = value` common vars);
   - Everything after the first partition is the **body**; a second partition ends the body and remaining lines are ignored;
   - Without a partition marker, the file is header-only (standalone lines without `=` are invalid).
4. **Two body modes (mutually exclusive `#:C:` vs `#:T:`)**:
   - **Columnar mode** (`#:C:` / `#:COLUMNS:` declared): each line splits by delimiter into positional values; missing trailing columns count as unquoted empty cells; extra trailing fields are ignored (implementations should emit a warning).
   - **Free key-value mode** (no `#:C:`): each line consists of delimiter-separated `key[:type]=value` pairs; inline `:type` overrides `#:T:`.
5. **Single-line records and escapes**: Each record occupies exactly 1 physical line; newlines, tabs, and quotes inside quoted strings use `\n`, `\r`, `\t`, `\"`, `\'`, `\\`. Unrecognized backslash escapes (e.g. `\q`) are preserved literally as `\q`.

---

## 4. Directives (Case-Insensitive)

| Short | Full | Syntax | Example | Description |
| :--- | :--- | :--- | :--- | :--- |
| `#:D:` | `#:DELIMITER:` | `#:D: <literal>` | `#:D: ,` / `#:DELIMITER: \|` | Sets literal field delimiter (single declaration only; default whitespace `[ \t]+`; write tab as `#:D: "\t"` or raw `\t`). Regex delimiters forbidden; must not contain `#`, `$`, `=`, `"`, `'`, `\n`, `\r`. |
| `#:C:` | `#:COLUMNS:` | `#:C: col1[:t1] ...` | `#:COLUMNS: id:int name:str?` | **Enables columnar mode** with ordered column names and types (single declaration, unique names). Mutually exclusive with `#:T:`. |
| `#:T:` | `#:TYPES:` | `#:T: k1:t1 k2=t2 ...` | `#:TYPES: id:int score:float` | **Default types for free KV mode** (multiple `#:T:` lines allowed and merged; keys must remain unique across lines; does not apply to common vars). Mutually exclusive with `#:C:`. |

---

## 5. Standard Type System

### 5.1 Base Types (9, No Single-Letter Abbreviations)
| Type | Rule |
| :--- | :--- |
| `str` | Raw text (default) |
| `int` | Strict ASCII decimal integer (optional `+`/`-`; underscores `_` and non-ASCII digits forbidden) |
| `float` | IEEE-754 floating-point number (underscores `_` forbidden; case-insensitive `inf`/`-inf`/`infinity`/`nan` accepted, though strict JSON exporters reject non-finite values) |
| `bool` | Case-insensitive: `true`/`yes`/`on`/`1` -> true; `false`/`no`/`off`/`0` -> false |
| `list` | Standard JSON array (quote when containing delimiter, e.g. `"[1, 2]"`) |
| `dict` | Standard JSON object (quote when containing delimiter, e.g. `'{"a": 1}'`) |
| `date` | Zero-padded `YYYY-MM-DD` or `YYYY/MM/DD` |
| `time` | Strict `HH:MM[:SS[.ffffff]]` (hour `00-23`, min/sec `00-59`, max 6 fractional digits) |
| `datetime` | Requires time part: `YYYY-MM-DD[T\| ]HH:MM:SS[.ffffff][Z\|+-HH:MM]` (max 6 fractional digits; also `YYYY/MM/DD HH:MM:SS`) |

### 5.2 Nullable Modifier `T?` & Quoting Semantics
| Input | Non-nullable `str` | Non-nullable non-`str` (e.g. `int`) | Nullable `T?` (e.g. `int?` / `str?`) |
| :--- | :--- | :--- | :--- |
| Unquoted `null` | `"null"` | Invalid | `null` |
| Unquoted empty cell | `""` | Invalid | `null` |
| Quoted `""` | `""` | Invalid | `""` |
| Quoted `"null"` | `"null"` | Invalid | `"null"` |

---

## 6. Variable Scoping & Escaping
- **Syntax**: Reference variables with `${var}` (whitespace inside braces allowed; `var` must satisfy `key`). Escape literal `${` as `\${`. Consecutive backslashes before `${` follow parity: an odd count escapes `${` (keeps `k // 2` backslashes, no expansion); an even count keeps `k // 2` backslashes and expands `${var}` (e.g. `"dir\\${name}"` expands to `dir\<name>`).
- **Scope**: Common variables or keys defined within the **same record**. A same-named key in a record overrides the common variable for that record only without leaking to other rows.
- **Evaluation order**: Collect all record pairs -> recursive variable substitution -> resolve `\${` escapes -> target type conversion.

---

## 7. Invalid Input Counterexamples
Compliant parsers must explicitly reject:
1. Header lines without `=`: `env prod` (missing `=` or `#:-` partition).
2. Invalid or quoted keys: `123id = 1`, `bad-key = 1`, `db.host = 1`, `"env" = prod`, `=val`, dangling colon `a: = 1`.
3. Declaring both `#:C:` and `#:T:`, duplicate `#:D:` or `#:C:`, unknown directives, non-partition `#:` lines inside the body, duplicate `#:C:` column names, duplicate `#:T:` keys (within or across lines), or duplicate header common vars.
4. Free KV entries missing `=` (`id=1, broken, name=Alice`) or duplicate keys within the same row (`id=1, id=2`).
5. Unterminated quotes (`name="Alice`), unexpected trailing chars after quotes (`a="foo"bar`), or regex delimiters (`#:D: //\s+//`).
6. Undefined variables, circular references (`a="${b}"` / `b="${a}"`), or cross-row references. Nested expansion is unsupported (in `${a_${b}}` only inner `${b}` is substituted; outer text is not re-evaluated). Non-`key` expressions like `${a.b}` are not treated as variable references.
7. `null` or empty cells in non-nullable non-string columns (e.g. `age:int`).
