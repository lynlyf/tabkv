// Zero-dependency DOM-based syntax highlighters for TabKV (.tkv) and JSON.
// Builds span nodes with textContent only (no innerHTML, XSS-safe).

const VAR_RE = /(\\*)\$\{\s*[A-Za-z_][A-Za-z0-9_]*\s*\}/g;
const NUM_RE = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
const DATE_TIME_RE = /^\d{4}[-/]\d{2}[-/]\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})?)?$|^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?$/;

function span(cls, text) {
  const el = document.createElement("span");
  el.className = cls;
  el.textContent = text;
  return el;
}

function appendWithVars(parent, text, baseClass) {
  let last = 0;
  VAR_RE.lastIndex = 0;
  let m;
  while ((m = VAR_RE.exec(text)) !== null) {
    const start = m.index;
    const slashes = m[1];
    if (start > last) {
      parent.append(span(baseClass, text.slice(last, start)));
    }
    if (slashes.length % 2 === 1) {
      parent.append(span("tok-escape", m[0]));
    } else {
      if (slashes.length > 0) {
        parent.append(span("tok-escape", slashes));
      }
      parent.append(span("tok-var", m[0].slice(slashes.length)));
    }
    last = VAR_RE.lastIndex;
  }
  if (last < text.length) {
    parent.append(span(baseClass, text.slice(last)));
  }
}

function appendValueTokens(parent, raw) {
  let i = 0;
  const n = raw.length;
  while (i < n) {
    const ch = raw[i];
    if (ch === '"' || ch === "'") {
      let j = i + 1;
      while (j < n) {
        if (raw[j] === "\\" && j + 1 < n) {
          j += 2;
          continue;
        }
        if (raw[j] === ch) {
          j += 1;
          break;
        }
        j += 1;
      }
      appendWithVars(parent, raw.slice(i, j), "tok-str");
      i = j;
      continue;
    }
    let j = i;
    while (j < n && raw[j] !== '"' && raw[j] !== "'" && raw[j] !== "," && raw[j] !== "|" && raw[j] !== "\t") {
      j += 1;
    }
    if (j === i) {
      parent.append(span("tok-punct", raw[i]));
      i += 1;
      continue;
    }
    const seg = raw.slice(i, j);
    const trimmed = seg.trim();
    if (!trimmed) {
      parent.append(document.createTextNode(seg));
    } else {
      const leadLen = seg.length - seg.trimStart().length;
      const trailLen = seg.length - seg.trimEnd().length;
      if (leadLen > 0) parent.append(document.createTextNode(seg.slice(0, leadLen)));
      const low = trimmed.toLowerCase();
      if (trimmed === "null") {
        parent.append(span("tok-null", trimmed));
      } else if (["true", "false", "yes", "no", "on", "off"].includes(low)) {
        parent.append(span("tok-bool", trimmed));
      } else if (NUM_RE.test(trimmed) || ["inf", "+inf", "-inf", "infinity", "+infinity", "-infinity", "nan", "+nan", "-nan"].includes(low)) {
        parent.append(span("tok-num", trimmed));
      } else if (DATE_TIME_RE.test(trimmed)) {
        parent.append(span("tok-date", trimmed));
      } else {
        appendWithVars(parent, trimmed, "tok-plain");
      }
      if (trailLen > 0) parent.append(document.createTextNode(seg.slice(seg.length - trailLen)));
    }
    i = j;
  }
}

function appendKeyType(parent, raw) {
  const colon = raw.indexOf(":");
  if (colon === -1) {
    parent.append(span("tok-key", raw));
    return;
  }
  parent.append(span("tok-key", raw.slice(0, colon)));
  parent.append(span("tok-punct", ":"));
  parent.append(span("tok-type", raw.slice(colon + 1)));
}

function appendDirectiveLine(parent, line) {
  const leadLen = line.length - line.trimStart().length;
  if (leadLen > 0) parent.append(document.createTextNode(line.slice(0, leadLen)));
  const content = line.slice(leadLen);

  // Split trailing unquoted # comment for display
  let quote = null;
  let commentIdx = -1;
  for (let i = 2; i < content.length; i += 1) {
    const ch = content[i];
    if (quote !== null) {
      if (ch === "\\" && i + 1 < content.length) {
        i += 1;
        continue;
      }
      if (ch === quote) quote = null;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === "#") {
      commentIdx = i;
      break;
    }
  }
  const codePart = commentIdx === -1 ? content : content.slice(0, commentIdx);
  const commentPart = commentIdx === -1 ? "" : content.slice(commentIdx);

  const m = /^(#:[A-Za-z]+:)(.*)$/.exec(codePart);
  if (!m) {
    parent.append(span("tok-dir", codePart));
  } else {
    const kw = m[1];
    const rest = m[2];
    const upper = kw.toUpperCase();
    parent.append(span("tok-dir", kw));
    if (upper === "#:C:" || upper === "#:COLUMNS:" || upper === "#:T:" || upper === "#:TYPES:") {
      const parts = rest.split(/(\s+)/);
      for (const part of parts) {
        if (!part) continue;
        if (/^\s+$/.test(part)) {
          parent.append(document.createTextNode(part));
        } else {
          const eq = part.indexOf("=");
          const sep = eq !== -1 ? eq : part.indexOf(":");
          if (sep === -1) {
            parent.append(span("tok-key", part));
          } else {
            parent.append(span("tok-key", part.slice(0, sep)));
            parent.append(span("tok-punct", part[sep]));
            parent.append(span("tok-type", part.slice(sep + 1)));
          }
        }
      }
    } else {
      appendValueTokens(parent, rest);
    }
  }
  if (commentPart) parent.append(span("tok-comment", commentPart));
}

function appendKvLine(parent, line, delimiter) {
  let i = 0;
  const n = line.length;
  while (i < n) {
    let quote = null;
    let j = i;
    while (j < n) {
      const ch = line[j];
      if (quote !== null) {
        if (ch === "\\" && j + 1 < n) {
          j += 2;
          continue;
        }
        if (ch === quote) quote = null;
      } else if (ch === '"' || ch === "'") {
        quote = ch;
      } else if (delimiter && delimiter !== " " && line.startsWith(delimiter, j)) {
        break;
      } else if ((!delimiter || delimiter === " ") && (ch === " " || ch === "\t")) {
        // Check whether this whitespace ends a key=value pair before the next key=
        const rest = line.slice(j);
        const eqBefore = line.slice(i, j).includes("=");
        if (eqBefore && /^\s+[A-Za-z_][A-Za-z0-9_]*(?::[A-Za-z_][A-Za-z0-9_]*\??)?\s*=/.test(rest)) {
          break;
        }
      }
      j += 1;
    }
    const seg = line.slice(i, j);
    const eq = seg.indexOf("=");
    if (eq !== -1) {
      const rawKey = seg.slice(0, eq);
      const trimmedKey = rawKey.trim();
      if (!trimmedKey) {
        parent.append(document.createTextNode(rawKey));
      } else {
        const lead = rawKey.length - rawKey.trimStart().length;
        const trail = rawKey.length - rawKey.trimEnd().length;
        if (lead > 0) parent.append(document.createTextNode(rawKey.slice(0, lead)));
        appendKeyType(parent, trimmedKey);
        if (trail > 0) parent.append(document.createTextNode(rawKey.slice(rawKey.length - trail)));
      }
      parent.append(span("tok-punct", "="));
      appendValueTokens(parent, seg.slice(eq + 1));
    } else {
      appendValueTokens(parent, seg);
    }
    if (j < n) {
      if (delimiter && delimiter !== " " && line.startsWith(delimiter, j)) {
        parent.append(span("tok-punct", delimiter));
        i = j + delimiter.length;
      } else {
        parent.append(document.createTextNode(line[j]));
        i = j + 1;
      }
    } else {
      i = j;
    }
  }
}

export function renderTabKVHighlighted(container, text, errorLine = null) {
  const frag = document.createDocumentFragment();
  const lines = text.split("\n");
  let inBody = false;
  let hasColumns = false;
  let delimiter = " ";

  for (let idx = 0; idx < lines.length; idx += 1) {
    const raw = lines[idx];
    const lineNum = idx + 1;
    const lineEl = document.createElement("span");
    lineEl.className = "hl-line";
    if (errorLine === lineNum) lineEl.classList.add("is-error-line");

    const ltrimmed = raw.replace(/^[ \t]+/, "");
    if (!inBody && ltrimmed.startsWith("#:-")) {
      inBody = true;
      lineEl.append(span("tok-partition", raw));
    } else if (inBody && raw.replace(/^ +/, "").startsWith("#:-")) {
      inBody = false;
      lineEl.append(span("tok-partition", raw));
    } else if (!inBody && ltrimmed.startsWith("#:")) {
      const upper = ltrimmed.toUpperCase();
      if (upper.startsWith("#:C:") || upper.startsWith("#:COLUMNS:")) {
        hasColumns = true;
      } else if (upper.startsWith("#:D:") || upper.startsWith("#:DELIMITER:")) {
        const m = /^#:[A-Za-z]+:[ \t]*(.*)$/.exec(ltrimmed);
        if (m) {
          const arg = m[1].split("#", 1)[0].trim();
          if (arg === '"\\t"' || arg === "'\\t'") delimiter = "\t";
          else if ((arg.startsWith('"') && arg.endsWith('"')) || (arg.startsWith("'") && arg.endsWith("'"))) {
            delimiter = arg.slice(1, -1);
          } else if (arg) {
            delimiter = arg;
          }
        }
      }
      appendDirectiveLine(lineEl, raw);
    } else if (ltrimmed.startsWith("#")) {
      lineEl.append(span("tok-comment", raw));
    } else if (!inBody) {
      appendKvLine(lineEl, raw, null);
    } else if (hasColumns) {
      appendValueTokens(lineEl, raw);
    } else {
      appendKvLine(lineEl, raw, delimiter);
    }

    if (idx < lines.length - 1) lineEl.append(document.createTextNode("\n"));
    frag.append(lineEl);
  }
  // Ensure trailing newline keeps scroll height matched with textarea.
  if (text.endsWith("\n")) frag.append(document.createTextNode("\n"));
  container.replaceChildren(frag);
}

const JSON_TOKEN_RE =
  /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|([{}[\],:])/g;

export function renderJsonHighlighted(container, jsonText) {
  const frag = document.createDocumentFragment();
  let last = 0;
  JSON_TOKEN_RE.lastIndex = 0;
  let m;
  while ((m = JSON_TOKEN_RE.exec(jsonText)) !== null) {
    if (m.index > last) {
      frag.append(document.createTextNode(jsonText.slice(last, m.index)));
    }
    if (m[1]) {
      if (m[2]) {
        frag.append(span("tok-key", m[1]));
        frag.append(span("tok-punct", m[2]));
      } else {
        frag.append(span("tok-str", m[1]));
      }
    } else if (m[3]) {
      frag.append(span(m[3] === "null" ? "tok-null" : "tok-bool", m[3]));
    } else if (m[4]) {
      frag.append(span("tok-num", m[4]));
    } else if (m[5]) {
      frag.append(span("tok-punct", m[5]));
    }
    last = JSON_TOKEN_RE.lastIndex;
  }
  if (last < jsonText.length) {
    frag.append(document.createTextNode(jsonText.slice(last)));
  }
  container.replaceChildren(frag);
}
