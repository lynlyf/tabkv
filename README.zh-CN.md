# TabKV

面向带公共参数头、支持 `${var}` 复用与基础类型校验的扁平批量记录格式（`.tkv`）及其零依赖 Python 实现。

[English](./README.md) · [规范 (v0.1)](./skills/tabkv/references/tabkv-spec-v0.1.md) · [Python API 与 CLI](./skills/tabkv/references/python_api.md) · [Agent 技能包](./skills/tabkv/SKILL.md)

## 与常见格式对比

| 格式 | 公共头 / `${var}` 复用 | 显式类型与 `T?` | 典型场景 |
| :--- | :---: | :---: | :--- |
| **TabKV** | 原生 | 原生 | 参数扫描、目录表、批量请求清单 |
| **CSV / TSV** | 无 | 无（全字符串） | 通用表格交换、Excel/Pandas |
| **JSONL / NDJSON** | 无（每行重复） | 隐式（无 schema） | 大规模日志、流式管道 |
| **JSON** | 无 | 隐式（无 schema） | 通用 API、配置交换 |
| **YAML / TOML** | YAML 锚点 / 无 | 隐式 | 应用配置、基础设施声明 |
| **Parquet / SQLite** | 表级元数据 | 原生 | 大数据分析、持久化查询 |

## 快速开始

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

res = tabkv.loads(text)          # 文件对象用 tabkv.load(fp, limit=N)
res.common_vars                  # {'agency': 'MOCK_NET', 'base_url': '...'}
res.to_records()                 # 合并公共变量后的列表
res.to_columnar()                # 按列聚合
res.to_json()                    # 严格 JSON 字符串（allow_nan=False）

tkv = tabkv.dumps(res.to_records(), auto_common=True)  # 或 tabkv.dump(data, fp)

# 大文件 O(1) 流式读取
rows = list(tabkv.load_stream(io.StringIO(text)))
```

`Parser` 默认严格对齐规范：`allow_unknown_directive`、`allow_duplicate_vars`、`allow_undefined_vars`、`coerce_int` 均为 `False`（`coerce_int=True` 允许 `"3.7"` 截断为 `3`）；另支持 `key_normalizer`、`on_type_error`（单字段回退）、`on_error`（仅通知并继续抛出）、`register_type_handler(name, fn)`、`check(fp)`、`check_all(fp, max_errors=50)`（`0` 不限）、`inspect_schema(fp)`。

## CLI

```bash
tabkv --help                                       # 内置指令、类型与键名速查
tabkv check data.tkv --all --max-errors 0          # O(1) 校验（默认严格；可加 --lenient）
tabkv schema data.tkv                              # O(1) 只读头部返回 Schema 摘要
tabkv to-json data.tkv --format ndjson --limit 10  # .tkv -> JSON（full | records | columnar | ndjson）
tabkv to-tkv data.json --suggest                   # 只读探测分隔符/列模式/公共变量与 schema 建议
tabkv to-tkv data.json --auto-common               # JSON 数组或 {common_vars, entries} -> .tkv
```

所有命令支持 `-` 作为 `stdin`；退出码：`0` 成功 / `1` 数据、编码或 JSON 错误 / `2` IO 错误；错误输出至 `stderr` JSON。

## 错误码

| 错误类 / 来源 | `code` | 场景 |
| :--- | :--- | :--- |
| `TabKVSyntaxError` | `SYNTAX_ERROR` | UTF-8 BOM、非法/互斥/重复指令、非法或重复键名、未闭合引号、缺 `=`、禁用分隔符等 |
| `TabKVTypeError` | `TYPE_ERROR` | 未知类型、非可空非字符串遇 `null`/空值、转换失败 |
| `TabKVRefError` | `REF_ERROR` | 循环变量引用或未定义变量（默认拒绝，可显式放宽） |
| CLI | `ENCODING_ERROR` / `JSON_ERROR` / `IO_ERROR` | 非法 UTF-8 / JSON 解析或序列化失败 / 文件读取失败 |

## Agent 使用

- **自包含技能包**：[skills/tabkv/SKILL.md](./skills/tabkv/SKILL.md)（内含英文 `references/`，无外部相对路径，可单独拷贝或软链至任意 agent skills 目录，如 `.agents/skills/tabkv`）。
- **无仓库/无 skill 时**：直接调用 `tabkv --help` 或 `python -c "import tabkv; help(tabkv)"` 获取内置语法、API 与 CLI 速查。
- **上下文控制流程**：先 `tabkv schema <file>` 只读头部，再 `tabkv to-json <file> --format ndjson --limit 10` 抽样预览（管道配 `head` 安全静默），批量校验用 `tabkv check <file> --all`（返回 `error_count` 与 `truncated`）。
