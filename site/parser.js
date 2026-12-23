// Zero-dependency client-side TabKV v0.1 parser (mirrors src/tabkv rules).

const KEY_REGEX = "[A-Za-z_][A-Za-z0-9_]*";
const KEY_RE = new RegExp(`^${KEY_REGEX}$`);
const TYPE_SPEC_RE = new RegExp(`^${KEY_REGEX}\\??$`);
const WS_RE = /[ \t]+/y;
const FORBIDDEN_DELIM_CHARS = '#$="\'\n\r';
const ESCAPE_MAP = { n: "\n", t: "\t", r: "\r", "\\": "\\", '"': '"', "'": "'" };

const INT_RE = /^[+-]?[0-9]+$/;
const FLOAT_RE = /^[+-]?(?:(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|inf|infinity|nan)$/i;
const DATE_RE = /^(\d{4})([-/.])(\d{2})\2(\d{2})$/;
const DATETIME_ISO_RE = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(?:Z|[+-]\d{2}:\d{2})?$/;
const DATETIME_ALT_RE = /^(\d{4})\/(\d{2})\/(\d{2}) (\d{2}):(\d{2}):(\d{2})$/;
const TIME_RE = /^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?$/;
const VAR_TOKEN_RE = new RegExp(`(\\\\*)(\\$\\{(?:\\s*(${KEY_REGEX})\\s*\\})?)`, "g");

export class TabKVError extends Error {
  constructor(code, message, line = null, extra = {}) {
    super(message);
    this.code = code;
    this.line = line;
    Object.assign(this, extra);
  }
}

function isValidKey(s) {
  return KEY_RE.test(s);
}

function isValidTypeSpec(s) {
  return TYPE_SPEC_RE.test(s);
}

function isValidDelimiter(d) {
  if (!d) return false;
  for (const ch of d) {
    if (FORBIDDEN_DELIM_CHARS.includes(ch)) return false;
  }
  return true;
}

function parseTypeSpec(spec) {
  if (spec.endsWith("?")) {
    return [spec.slice(0, -1).trim(), true];
  }
  return [spec, false];
}

function splitKeyType(rawKey, lineNum) {
  const idx = rawKey.lastIndexOf(":");
  if (idx === -1) return [rawKey, null];
  const keyPart = rawKey.slice(0, idx).trim();
  const typePart = rawKey.slice(idx + 1).trim();
  if (!typePart) {
    throw new TabKVError("SYNTAX_ERROR", `Missing type name after ':' in '${rawKey}'.`, lineNum);
  }
  return [keyPart, typePart];
}

function consumeBackslashRun(s, i) {
  let j = i;
  while (j < s.length && s[j] === "\\") j += 1;
  if (j - i >= 2 && s.startsWith("${", j)) {
    return [s.slice(i, j), j];
  }
  return null;
}

function readQuotedToken(s, start, lineNum) {
  const quote = s[start];
  let out = "";
  let i = start + 1;
  while (i < s.length) {
    const ch = s[i];
    if (ch === "\\") {
      const run = consumeBackslashRun(s, i);
      if (run) {
        out += run[0];
        i = run[1];
        continue;
      }
      if (i + 1 < s.length && Object.prototype.hasOwnProperty.call(ESCAPE_MAP, s[i + 1])) {
        out += ESCAPE_MAP[s[i + 1]];
        i += 2;
        continue;
      }
    }
    if (ch === quote) return [out, i + 1];
    out += ch;
    i += 1;
  }
  throw new TabKVError("SYNTAX_ERROR", "Unterminated quoted string.", lineNum);
}

function decodeValue(rawValue, lineNum) {
  const s = rawValue.trim();
  if (!s) return ["", false];
  if (s[0] !== '"' && s[0] !== "'") return [s, false];
  const [decoded, end] = readQuotedToken(s, 0, lineNum);
  const trailing = s.slice(end).trim();
  if (trailing) {
    throw new TabKVError(
      "SYNTAX_ERROR",
      `Unexpected trailing characters after quoted value: '${trailing}'.`,
      lineNum,
    );
  }
  return [decoded, true];
}

function findDelimiterSpan(s, pos, delimiter) {
  if (delimiter === null || delimiter === " ") {
    WS_RE.lastIndex = pos;
    const m = WS_RE.exec(s);
    return m ? WS_RE.lastIndex : null;
  }
  return s.startsWith(delimiter, pos) ? pos + delimiter.length : null;
}

function trimSpacesOnly(s) {
  return s.replace(/^ +| +$/g, "");
}

function stripForDelimiter(s, delimiter) {
  if (!s.trim()) return "";
  if (delimiter === "\t") return trimSpacesOnly(s);
  if (delimiter !== null && delimiter !== delimiter.trim()) return s;
  return s.trim();
}

function splitFieldsWithQuotes(input, delimiter, lineNum) {
  const s = stripForDelimiter(input, delimiter);
  if (!s) return [];

  const fields = [];
  let buf = "";
  let quote = null;
  let stripOuterQuote = false;
  let fieldWasQuoted = false;
  let i = 0;

  while (i < s.length) {
    const ch = s[i];
    if (quote !== null) {
      if (ch === "\\") {
        if (stripOuterQuote) {
          const run = consumeBackslashRun(s, i);
          if (run) {
            buf += run[0];
            i = run[1];
            continue;
          }
        }
        if (i + 1 < s.length && Object.prototype.hasOwnProperty.call(ESCAPE_MAP, s[i + 1])) {
          buf += stripOuterQuote ? ESCAPE_MAP[s[i + 1]] : ch + s[i + 1];
          i += 2;
          continue;
        }
      }
      if (ch === quote) {
        if (!stripOuterQuote) buf += ch;
        quote = null;
        i += 1;
        if (stripOuterQuote) {
          stripOuterQuote = false;
          if (findDelimiterSpan(s, i, delimiter) === null) {
            if (delimiter !== null && delimiter !== " " && !delimiter.startsWith(" ")) {
              while (i < s.length && (s[i] === " " || s[i] === "\t")) {
                if (delimiter === "\t" && s[i] === "\t") break;
                i += 1;
              }
            }
            if (i < s.length && findDelimiterSpan(s, i, delimiter) === null) {
              throw new TabKVError(
                "SYNTAX_ERROR",
                `Unexpected trailing characters after quote near '${s.slice(i)}'.`,
                lineNum,
              );
            }
          }
        }
        continue;
      }
      buf += ch;
      i += 1;
      continue;
    }

    if (ch === '"' || ch === "'") {
      quote = ch;
      if (!buf.trim()) {
        stripOuterQuote = true;
        fieldWasQuoted = true;
        buf = "";
      } else {
        stripOuterQuote = false;
        buf += ch;
      }
      i += 1;
      continue;
    }

    const delimEnd = findDelimiterSpan(s, i, delimiter);
    if (delimEnd !== null) {
      fields.push([fieldWasQuoted ? buf : buf.trim(), fieldWasQuoted]);
      buf = "";
      fieldWasQuoted = false;
      i = delimEnd;
      continue;
    }

    buf += ch;
    i += 1;
  }

  if (quote !== null) {
    throw new TabKVError("SYNTAX_ERROR", "Unterminated quoted string.", lineNum);
  }
  fields.push([fieldWasQuoted ? buf : buf.trim(), fieldWasQuoted]);
  return fields;
}

function parseAssignmentsWithQuotes(input, delimiter, lineNum) {
  const s = stripForDelimiter(input, delimiter);
  if (!s) return new Map();

  const parsed = new Map();
  if (delimiter !== null && delimiter !== " ") {
    for (const [field] of splitFieldsWithQuotes(s, delimiter, lineNum)) {
      if (!field) continue;
      const eq = field.indexOf("=");
      if (eq === -1) {
        throw new TabKVError("SYNTAX_ERROR", `Expected 'key=value' assignment, got '${field}'.`, lineNum);
      }
      const key = field.slice(0, eq).trim();
      if (!key) throw new TabKVError("SYNTAX_ERROR", "Empty key in assignment.", lineNum);
      if (parsed.has(key)) throw new TabKVError("SYNTAX_ERROR", `Duplicate key '${key}' in entry.`, lineNum);
      parsed.set(key, decodeValue(field.slice(eq + 1), lineNum));
    }
    return parsed;
  }

  let i = 0;
  while (i < s.length) {
    while (i < s.length && /\s/.test(s[i])) i += 1;
    if (i >= s.length) break;
    const eq = s.indexOf("=", i);
    if (eq === -1) {
      throw new TabKVError("SYNTAX_ERROR", `Expected 'key=value' assignment near '${s.slice(i)}'.`, lineNum);
    }
    const key = s.slice(i, eq).trim();
    i = eq + 1;
    while (i < s.length && /\s/.test(s[i])) i += 1;

    let value;
    let isQuoted;
    if (i < s.length && (s[i] === '"' || s[i] === "'")) {
      [value, i] = readQuotedToken(s, i, lineNum);
      if (i < s.length && !/\s/.test(s[i])) {
        throw new TabKVError("SYNTAX_ERROR", `Unexpected trailing characters after quote near '${s.slice(i)}'.`, lineNum);
      }
      isQuoted = true;
    } else {
      const start = i;
      while (i < s.length && !/\s/.test(s[i])) i += 1;
      value = s.slice(start, i);
      isQuoted = false;
    }
    if (!key) throw new TabKVError("SYNTAX_ERROR", "Empty key in assignment.", lineNum);
    if (parsed.has(key)) throw new TabKVError("SYNTAX_ERROR", `Duplicate key '${key}' in entry.`, lineNum);
    parsed.set(key, [value, isQuoted]);
  }
  return parsed;
}

function matchPrefix(line, prefixes) {
  const upper = line.toUpperCase();
  for (const prefix of prefixes) {
    if (upper.startsWith(prefix)) return line.slice(prefix.length);
  }
  return null;
}

function stripDirectiveComment(line, lineNum, preserveTab) {
  let quote = null;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (quote !== null) {
      if (ch === "\\" && i + 1 < line.length) {
        i += 1;
        continue;
      }
      if (ch === quote) quote = null;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === "#") {
      const raw = line.slice(0, i);
      return preserveTab ? trimSpacesOnly(raw) : raw.trim();
    }
  }
  if (quote !== null) {
    throw new TabKVError("SYNTAX_ERROR", "Unterminated quoted string in directive.", lineNum);
  }
  return preserveTab ? trimSpacesOnly(line) : line.trim();
}

function parseDirectives(directiveLines) {
  let delimiter = null;
  let columnDefs = [];
  const typeDefs = {};

  for (const [rawLine, lineNum] of directiveLines) {
    const line = trimSpacesOnly(rawLine);
    let rest;
    if ((rest = matchPrefix(line, ["#:D:", "#:DELIMITER:"])) !== null) {
      if (delimiter !== null) {
        throw new TabKVError("SYNTAX_ERROR", "Duplicate '#:D:'/'#:DELIMITER:' directive in header.", lineNum);
      }
      const raw = stripDirectiveComment(rest, lineNum, true);
      const content = raw && [...raw].every((c) => c === "\t") ? raw : decodeValue(raw, lineNum)[0];
      if (!content) {
        throw new TabKVError("SYNTAX_ERROR", "Missing delimiter specification in '#:D:'/'#:DELIMITER:'.", lineNum);
      }
      if (content.startsWith("//") && (content.endsWith("//") || content.endsWith("//i"))) {
        throw new TabKVError("SYNTAX_ERROR", "Regex delimiters ('//...//') are not supported.", lineNum);
      }
      if (!isValidDelimiter(content)) {
        throw new TabKVError("SYNTAX_ERROR", `Invalid delimiter '${content}'.`, lineNum);
      }
      delimiter = content;
    } else if ((rest = matchPrefix(line, ["#:C:", "#:COLUMNS:"])) !== null) {
      if (columnDefs.length > 0) {
        throw new TabKVError("SYNTAX_ERROR", "Duplicate '#:C:'/'#:COLUMNS:' directive in header.", lineNum);
      }
      if (Object.keys(typeDefs).length > 0) {
        throw new TabKVError("SYNTAX_ERROR", "'#:C:'/'#:COLUMNS:' and '#:T:'/'#:TYPES:' are mutually exclusive.", lineNum);
      }
      const content = stripDirectiveComment(rest, lineNum, false);
      if (!content) {
        throw new TabKVError("SYNTAX_ERROR", "Missing column definitions in '#:C:'/'#:COLUMNS:'.", lineNum);
      }
      const seen = new Set();
      columnDefs = content.split(/\s+/).map((part) => {
        const colon = part.indexOf(":");
        const colName = (colon === -1 ? part : part.slice(0, colon)).trim();
        const colType = colon === -1 ? null : part.slice(colon + 1).trim();
        if (!colName || !isValidKey(colName)) {
          throw new TabKVError("SYNTAX_ERROR", `Invalid column name '${colName}'.`, lineNum);
        }
        if (colType !== null && (!colType || !isValidTypeSpec(colType))) {
          const hint = part.includes(",") ? " Definitions are space-separated." : "";
          throw new TabKVError("SYNTAX_ERROR", `Invalid type '${colType}' for column '${colName}'.${hint}`, lineNum);
        }
        if (seen.has(colName)) {
          throw new TabKVError("SYNTAX_ERROR", `Duplicate column name '${colName}'.`, lineNum);
        }
        seen.add(colName);
        return [colName, colType];
      });
    } else if ((rest = matchPrefix(line, ["#:T:", "#:TYPES:"])) !== null) {
      if (columnDefs.length > 0) {
        throw new TabKVError("SYNTAX_ERROR", "'#:C:'/'#:COLUMNS:' and '#:T:'/'#:TYPES:' are mutually exclusive.", lineNum);
      }
      const content = stripDirectiveComment(rest, lineNum, false);
      if (!content) {
        throw new TabKVError("SYNTAX_ERROR", "Missing type definitions in '#:T:'/'#:TYPES:'.", lineNum);
      }
      for (const part of content.split(/\s+/)) {
        const eq = part.indexOf("=");
        const colon = part.indexOf(":");
        if (eq === -1 && colon === -1) {
          throw new TabKVError("SYNTAX_ERROR", `Invalid '#:T:' entry '${part}'. Expected 'key:type'.`, lineNum);
        }
        const sep = eq !== -1 ? eq : colon;
        const key = part.slice(0, sep).trim();
        const typeStr = part.slice(sep + 1).trim();
        if (!key || !typeStr || !isValidKey(key) || !isValidTypeSpec(typeStr)) {
          const hint = part.includes(",") ? " Definitions are space-separated." : "";
          throw new TabKVError("SYNTAX_ERROR", `Invalid key or type '${part}' in '#:T:'.${hint}`, lineNum);
        }
        if (Object.prototype.hasOwnProperty.call(typeDefs, key)) {
          throw new TabKVError("SYNTAX_ERROR", `Duplicate type definition '${key}' in '#:T:'.`, lineNum);
        }
        typeDefs[key] = typeStr;
      }
    } else {
      throw new TabKVError("SYNTAX_ERROR", `Unknown directive: '${line}'`, lineNum);
    }
  }

  return {
    delimiter: delimiter === null ? " " : delimiter,
    columnDefs,
    typeDefs,
  };
}

function isValidCalendarDate(year, month, day) {
  const y = Number(year);
  const m = Number(month);
  const d = Number(day);
  if (m < 1 || m > 12 || d < 1 || d > 31) return false;
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

function convertValue(valueStr, typeSpec, key, lineNum, isQuoted) {
  if (!typeSpec) return valueStr;
  const [baseType, isNullable] = parseTypeSpec(typeSpec);
  if (isNullable && !isQuoted && (valueStr === "" || valueStr === "null")) {
    return null;
  }

  const fail = (msg) => {
    throw new TabKVError("TYPE_ERROR", msg, lineNum, { key, expected_type: typeSpec, value: valueStr });
  };

  switch (baseType) {
    case "str":
      return valueStr;
    case "int":
      if (!INT_RE.test(valueStr)) fail(`Invalid int format: '${valueStr}'`);
      return Number.parseInt(valueStr, 10);
    case "float": {
      if (!FLOAT_RE.test(valueStr)) fail(`Invalid float format: '${valueStr}'`);
      const low = valueStr.toLowerCase();
      if (low === "inf" || low === "+inf" || low === "infinity" || low === "+infinity") {
        return Infinity;
      }
      if (low === "-inf" || low === "-infinity") return -Infinity;
      if (low === "nan" || low === "+nan" || low === "-nan") return NaN;
      return Number(valueStr);
    }
    case "bool": {
      const low = valueStr.toLowerCase();
      if (["true", "yes", "on", "1"].includes(low)) return true;
      if (["false", "no", "off", "0"].includes(low)) return false;
      fail(`Invalid bool format: '${valueStr}'`);
    }
    case "list": {
      try {
        const parsed = JSON.parse(valueStr);
        if (!Array.isArray(parsed)) fail(`Parsed JSON is not a list: '${valueStr}'`);
        return parsed;
      } catch (e) {
        if (e instanceof TabKVError) throw e;
        fail(`Invalid JSON list format: '${valueStr}'`);
      }
    }
    case "dict": {
      try {
        const parsed = JSON.parse(valueStr);
        if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
          fail(`Parsed JSON is not a dict: '${valueStr}'`);
        }
        return parsed;
      } catch (e) {
        if (e instanceof TabKVError) throw e;
        fail(`Invalid JSON dict format: '${valueStr}'`);
      }
    }
    case "date": {
      const m = DATE_RE.exec(valueStr);
      if (!m || m[2] === "." || !isValidCalendarDate(m[1], m[3], m[4])) {
        fail(`Invalid date format: '${valueStr}'`);
      }
      return `${m[1]}-${m[3]}-${m[4]}`;
    }
    case "time":
      if (!TIME_RE.test(valueStr)) fail(`Invalid time format: '${valueStr}'`);
      return valueStr;
    case "datetime": {
      let m = DATETIME_ISO_RE.exec(valueStr);
      if (m) {
        if (!isValidCalendarDate(m[1], m[2], m[3]) || Number(m[4]) > 23 || Number(m[5]) > 59 || Number(m[6]) > 59) {
          fail(`Invalid datetime value: '${valueStr}'`);
        }
        return valueStr;
      }
      m = DATETIME_ALT_RE.exec(valueStr);
      if (m && isValidCalendarDate(m[1], m[2], m[3]) && Number(m[4]) <= 23 && Number(m[5]) <= 59 && Number(m[6]) <= 59) {
        return `${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}:${m[6]}`;
      }
      fail(`Invalid datetime format: '${valueStr}'`);
    }
    default:
      fail(`Unknown type '${typeSpec}' for key '${key}'.`);
  }
}

function substituteVars(valueStr, scope, lineNum, visited) {
  return valueStr.replace(VAR_TOKEN_RE, (_full, slashes, token, refVar) => {
    const half = "\\".repeat(Math.floor(slashes.length / 2));
    if (slashes.length % 2 === 1 || !refVar) {
      return half + token;
    }
    if (visited.includes(refVar)) {
      const path = [...visited, refVar].join(" -> ");
      throw new TabKVError("REF_ERROR", `Circular reference for '${refVar}'. Path: ${path}.`, lineNum);
    }
    if (Object.prototype.hasOwnProperty.call(scope, refVar)) {
      return half + substituteVars(scope[refVar], scope, lineNum, [...visited, refVar]);
    }
    throw new TabKVError("REF_ERROR", `Undefined variable '${refVar}'.`, lineNum);
  });
}

export function parseTabKV(text) {
  if (text.startsWith("\ufeff")) {
    throw new TabKVError("SYNTAX_ERROR", "UTF-8 BOM is not allowed.", 1);
  }
  const lines = text.split(/\r?\n/);
  const directiveLines = [];
  const commonLines = [];
  let bodyStart = lines.length;

  for (let i = 0; i < lines.length; i += 1) {
    const raw = lines[i];
    const lineNum = i + 1;
    const ltrimmed = raw.replace(/^[ \t]+/, "");
    if (!ltrimmed) continue;
    if (ltrimmed.startsWith("#:")) {
      if (ltrimmed.startsWith("#:-")) {
        bodyStart = i + 1;
        break;
      }
      const upper = ltrimmed.toUpperCase();
      if (upper.startsWith("#:D:") || upper.startsWith("#:DELIMITER:")) {
        directiveLines.push([ltrimmed.replace(/ +$/, ""), lineNum]);
      } else {
        directiveLines.push([ltrimmed.trimEnd(), lineNum]);
      }
      continue;
    }
    if (ltrimmed.startsWith("#")) continue;
    commonLines.push([raw.trim(), lineNum]);
  }

  const directives = parseDirectives(directiveLines);
  const rawCommon = {};
  const commonTypes = {};
  const commonQuoted = {};
  const commonLineNums = {};

  for (const [content, lineNum] of commonLines) {
    const eq = content.indexOf("=");
    if (eq === -1) {
      throw new TabKVError("SYNTAX_ERROR", `Common variable line must contain '=': '${content}'`, lineNum);
    }
    const [key, inlineType] = splitKeyType(content.slice(0, eq).trim(), lineNum);
    const [val, isQuoted] = decodeValue(content.slice(eq + 1), lineNum);
    if (!isValidKey(key)) {
      throw new TabKVError("SYNTAX_ERROR", `Invalid key '${key}'.`, lineNum);
    }
    if (Object.prototype.hasOwnProperty.call(rawCommon, key)) {
      throw new TabKVError("SYNTAX_ERROR", `Duplicate common variable '${key}'.`, lineNum);
    }
    rawCommon[key] = val;
    commonQuoted[key] = isQuoted;
    commonLineNums[key] = lineNum;
    if (inlineType) commonTypes[key] = inlineType;
  }

  const commonVars = {};
  for (const [key, strVal] of Object.entries(rawCommon)) {
    const lineNum = commonLineNums[key];
    const substituted = substituteVars(strVal, rawCommon, lineNum, [key]);
    commonVars[key] = convertValue(substituted, commonTypes[key] || null, key, lineNum, commonQuoted[key]);
  }

  const colTypeMap = {};
  for (const [name, colType] of directives.columnDefs) {
    if (colType) colTypeMap[name] = colType;
  }

  const entries = [];
  const warnings = [];
  for (let i = bodyStart; i < lines.length; i += 1) {
    const raw = lines[i];
    const lineNum = i + 1;
    const stripped = stripForDelimiter(raw, directives.delimiter);
    if (!stripped) continue;
    if (stripped.startsWith("#:")) {
      if (stripped.startsWith("#:-")) break;
      throw new TabKVError(
        "SYNTAX_ERROR",
        `Directives are only allowed in the header before '#:-': '${stripped}'.`,
        lineNum,
      );
    }
    if (stripped.startsWith("#")) continue;

    let entryRaw = {};
    let inlineTypes = {};
    let quotedFlags = {};

    if (directives.columnDefs.length > 0) {
      const parts = splitFieldsWithQuotes(stripped, directives.delimiter, lineNum);
      for (let c = 0; c < directives.columnDefs.length; c += 1) {
        const [colName] = directives.columnDefs[c];
        if (c < parts.length) {
          const [v, q] = parts[c];
          entryRaw[colName] = q ? v : v.trim();
          quotedFlags[colName] = q;
        } else {
          entryRaw[colName] = "";
          quotedFlags[colName] = false;
        }
      }
      if (parts.length > directives.columnDefs.length) {
        warnings.push(`Line ${lineNum}: ignored ${parts.length - directives.columnDefs.length} extra field(s).`);
      }
    } else {
      const rawMap = parseAssignmentsWithQuotes(stripped, directives.delimiter, lineNum);
      for (const [rawKey, [val, isQuoted]] of rawMap.entries()) {
        const [key, inlineType] = splitKeyType(rawKey, lineNum);
        if (!isValidKey(key)) {
          throw new TabKVError("SYNTAX_ERROR", `Invalid key '${key}'.`, lineNum);
        }
        if (Object.prototype.hasOwnProperty.call(entryRaw, key)) {
          throw new TabKVError("SYNTAX_ERROR", `Duplicate key '${key}' in entry.`, lineNum);
        }
        entryRaw[key] = val;
        quotedFlags[key] = isQuoted;
        if (inlineType) inlineTypes[key] = inlineType;
      }
    }

    const scope = { ...rawCommon, ...entryRaw };
    const processed = {};
    for (const [key, strVal] of Object.entries(entryRaw)) {
      const targetType = inlineTypes[key] || colTypeMap[key] || directives.typeDefs[key] || null;
      const substituted = substituteVars(strVal, scope, lineNum, [key]);
      processed[key] = convertValue(substituted, targetType, key, lineNum, quotedFlags[key]);
    }
    entries.push(processed);
  }

  const records = entries.map((entry) => ({ ...commonVars, ...entry }));
  const colNames =
    directives.columnDefs.length > 0
      ? directives.columnDefs.map(([n]) => n)
      : [...new Set(entries.flatMap((e) => Object.keys(e)))].sort();

  const columnar = {};
  if (entries.length > 0) {
    for (const name of colNames) {
      columnar[name] = entries.map((e) => (Object.prototype.hasOwnProperty.call(e, name) ? e[name] : null));
    }
  }

  const schema = {
    delimiter: directives.delimiter,
    mode: directives.columnDefs.length > 0 ? "columnar" : "key-value",
    columns: directives.columnDefs.map(([name, t]) => ({ name, type: t || "str" })),
    types: directives.typeDefs,
    common_vars: Object.keys(commonVars),
  };

  return { common_vars: commonVars, entries, records, columnar, schema, warnings };
}
