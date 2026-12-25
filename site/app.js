import { parseTabKV, TabKVError } from "./parser.js";
import { renderJsonHighlighted, renderTabKVHighlighted } from "./highlight.js";

const SAMPLES = {
  columnar: `base_url = https://example.invalid/events
#:D: ,
#:C: id:str time:datetime mag:float err:float? url:str
#:---
e1, 2026-01-03T04:12:18Z, 5.2, 0.1, "\${base_url}/\${id}"
e2, 2026-01-03T07:45:02Z, 4.1, null, "\${base_url}/\${id}"`,
  kv: `solver = wave2d
#:D: |
#:T: steps:int dt:float tags:list
#:---
run=r1 | steps=2000 | dt=0.001 | damping:float=0.02
run=r2 | steps=4000 | dt=0.0005 | tags='["gpu", "fp32"]'`,
  catalog: `# Simulated regional earthquake catalog (synthetic offline data)
agency = MOCK_NET
catalog = demo_reloc_v1
datum = WGS84
mag_scale = Mw

#:DELIMITER: ,
#:COLUMNS: event_id:str origin_time:datetime lat:float lon:float depth_km:float mag:float mag_err:float? note:str
#:---
SIM_2026_0001, 2026-01-03T04:12:18.4Z, 35.612, 139.845, 24.5, 5.2, 0.1, "synthetic offshore"
SIM_2026_0002, 2026-01-03T07:45:02.0Z, 35.598, 139.861, 22.1, 4.1, null, "synthetic aftershock"
SIM_2026_0003, 2026-01-04T19:03:55.2Z, 35.630, 139.812, 28.0, 4.8, , "missing uncertainty"`,
  cmt: `# Simulated CMT moment tensor solutions (synthetic offline data)
catalog = mock_cmt_v1
unit = dyn_cm

#:DELIMITER: |
#:TYPES: event_id:str centroid_time:datetime depth_km:float mw:float half_duration:float mt:dict nodal_planes:list
#:---
event_id=SIM_2026_0001 | centroid_time=2026-01-03T04:12:21.5Z | depth_km=26.2 | mw=5.2 | mt='{"mrr": 1.4e24, "mtt": -1.1e24, "mpp": -0.3e24, "mrt": 0.5e24, "mrp": -0.2e24, "mtp": 0.4e24}' | nodal_planes='[[215, 42, 78], [51, 49, 101]]'
event_id=SIM_2026_0003 | centroid_time=2026-01-04T19:03:58.0Z | depth_km=29.4 | mw=4.8 | half_duration=0.8 | mt='{"mrr": -0.6e23, "mtt": 0.4e23, "mpp": 0.2e23, "mrt": 0.1e23, "mrp": -0.3e23, "mtp": 0.2e23}' | nodal_planes='[[140, 65, -25], [241, 67, -153]]'`,
  fdsnws: `# Simulated FDSNWS dataselect manifest (offline mock)
base_url = https://mock.example.invalid/fdsnws/dataselect/1/query
nodata:int = 404
start_time:datetime = 2026-01-01T00:00:00Z
end_time:datetime = 2026-01-01T01:00:00Z

#:COLUMNS: net:str sta:str loc:str? cha:str start:datetime end:datetime
#:---
IU ANMO 00 BHZ \${start_time} \${end_time}
IU COLA null BH? \${start_time} 2026-01-01T02:00:00Z
IC BJT 00 HHZ 2026-01-01T00:30:00Z \${end_time}`,
  sweep: `# Simulated parameter sweep manifest
solver = acoustic_2d
dt:float = 0.001
n_steps:int = 2000
out_root = /tmp/sim_runs

#:DELIMITER: ,
#:COLUMNS: run_id:str seed:int damping:float? freq_hz:float out_dir:str
#:---
run_001, 42, null, 5.0, "\${out_root}/\${run_id}"
run_002, 43, 0.02, 8.0, "\${out_root}/\${run_id}"
run_003, 44, , 12.5, "\${out_root}/\${run_id}"`,
};

const THEMES = ["auto", "light", "dark"];
const THEME_LABELS = { auto: "Auto", light: "Light", dark: "Dark" };

const inputEl = document.getElementById("tkv-input");
const highlightEl = document.getElementById("tkv-highlight");
const gutterEl = document.getElementById("tkv-gutter");
const outputEl = document.getElementById("output-body");
const badgeEl = document.getElementById("status-badge");
const metaEl = document.getElementById("status-meta");
const copyOutputBtn = document.getElementById("copy-output");
const copyInputBtn = document.getElementById("copy-input");
const themeBtn = document.getElementById("theme-toggle");
const sampleButtons = [...document.querySelectorAll(".sample-btn")];
const tabButtons = [...document.querySelectorAll(".tab-btn")];

let currentView = "table";
let lastJsonText = "";

function renderGutter(text, errorLine = null) {
  const count = text.split("\n").length;
  const frag = document.createDocumentFragment();
  for (let i = 1; i <= count; i += 1) {
    const num = document.createElement("span");
    num.className = "gutter-num";
    if (errorLine === i) num.classList.add("is-error-line");
    num.textContent = String(i);
    frag.append(num);
  }
  gutterEl.replaceChildren(frag);
}

function syncScroll() {
  const pre = highlightEl.parentElement;
  if (pre) {
    pre.scrollTop = inputEl.scrollTop;
    pre.scrollLeft = inputEl.scrollLeft;
  }
  gutterEl.scrollTop = inputEl.scrollTop;
}

function renderJson(data) {
  const pre = document.createElement("pre");
  const code = document.createElement("code");
  lastJsonText = JSON.stringify(data, null, 2);
  renderJsonHighlighted(code, lastJsonText);
  pre.append(code);
  outputEl.replaceChildren(pre);
}

function appendCommonStrip(container, commonVars) {
  const entries = Object.entries(commonVars || {});
  if (entries.length === 0) return;

  const strip = document.createElement("div");
  strip.className = "common-strip";

  const label = document.createElement("span");
  label.className = "common-strip-label";
  label.textContent = `Common Header (${entries.length})`;
  strip.append(label);

  const pills = document.createElement("div");
  pills.className = "common-pills";
  for (const [k, v] of entries) {
    const chip = document.createElement("span");
    chip.className = "kv-chip";

    const keyEl = document.createElement("span");
    keyEl.className = "kv-chip-key";
    keyEl.textContent = k;

    const eqEl = document.createElement("span");
    eqEl.className = "kv-chip-eq";
    eqEl.textContent = "=";

    const valEl = document.createElement("span");
    valEl.className = "kv-chip-val";
    if (v === null) {
      valEl.classList.add("is-null");
      valEl.textContent = "null";
    } else if (typeof v === "boolean") {
      valEl.classList.add("is-bool");
      valEl.textContent = String(v);
    } else if (typeof v === "number") {
      valEl.classList.add("is-num");
      valEl.textContent = String(v);
    } else if (typeof v === "object") {
      valEl.textContent = JSON.stringify(v);
    } else {
      valEl.classList.add("is-str");
      valEl.textContent = String(v);
    }

    chip.append(keyEl, eqEl, valEl);
    pills.append(chip);
  }
  strip.append(pills);
  container.append(strip);
}

function appendObjectCell(td, val) {
  const box = document.createElement("div");
  box.className = "json-chip";
  if (Array.isArray(val)) {
    for (const item of val) {
      const tag = document.createElement("span");
      tag.className = "mini-tag";
      tag.textContent = typeof item === "object" ? JSON.stringify(item) : String(item);
      box.append(tag);
    }
  } else {
    for (const [k, v] of Object.entries(val)) {
      const tag = document.createElement("span");
      tag.className = "mini-tag";
      tag.textContent = `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`;
      box.append(tag);
    }
  }
  td.append(box);
}

function renderTable(parsed) {
  const frag = document.createDocumentFragment();
  appendCommonStrip(frag, parsed.common_vars);

  if (parsed.entries.length === 0) {
    const p = document.createElement("p");
    p.className = "section-note";
    p.textContent = "No body entries.";
    frag.append(p);
    outputEl.replaceChildren(frag);
    lastJsonText = JSON.stringify(parsed.common_vars, null, 2);
    return;
  }
  const typeByCol = new Map();
  for (const col of parsed.schema.columns) {
    typeByCol.set(col.name, col.type);
  }
  for (const [k, v] of Object.entries(parsed.schema.types || {})) {
    if (!typeByCol.has(k)) typeByCol.set(k, v);
  }

  const cols =
    parsed.schema.columns.length > 0
      ? parsed.schema.columns.map((c) => c.name)
      : [...new Set(parsed.entries.flatMap((e) => Object.keys(e)))].sort();

  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  wrap.tabIndex = 0;

  const table = document.createElement("table");
  table.className = "table-compact table-visual";
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");

  const idxTh = document.createElement("th");
  idxTh.className = "row-idx";
  idxTh.textContent = "#";
  headRow.append(idxTh);

  for (const col of cols) {
    const th = document.createElement("th");
    const box = document.createElement("span");
    box.className = "col-head";
    const nameEl = document.createElement("span");
    nameEl.textContent = col;
    box.append(nameEl);
    if (typeByCol.has(col)) {
      const pill = document.createElement("span");
      pill.className = "type-pill";
      pill.textContent = typeByCol.get(col);
      box.append(pill);
    }
    th.append(box);
    headRow.append(th);
  }
  thead.append(headRow);
  table.append(thead);

  const tbody = document.createElement("tbody");
  for (let rowIdx = 0; rowIdx < parsed.entries.length; rowIdx += 1) {
    const entry = parsed.entries[rowIdx];
    const tr = document.createElement("tr");

    const idxTd = document.createElement("td");
    idxTd.className = "row-idx";
    idxTd.textContent = String(rowIdx + 1);
    tr.append(idxTd);

    for (const col of cols) {
      const td = document.createElement("td");
      const val = Object.prototype.hasOwnProperty.call(entry, col) ? entry[col] : null;
      if (val === null) {
        const pill = document.createElement("span");
        pill.className = "null-pill";
        pill.textContent = "null";
        td.append(pill);
      } else if (typeof val === "boolean") {
        const pill = document.createElement("span");
        pill.className = val ? "bool-pill" : "bool-pill is-false";
        pill.textContent = String(val);
        td.append(pill);
      } else if (typeof val === "number") {
        td.className = "num-cell";
        td.textContent = String(val);
      } else if (typeof val === "object") {
        appendObjectCell(td, val);
      } else {
        const s = String(val);
        if (/^\d{4}-\d{2}-\d{2}T/.test(s) || /^https?:\/\//.test(s)) {
          td.className = "mono-cell";
        }
        td.textContent = s;
      }
      tr.append(td);
    }
    tbody.append(tr);
  }
  table.append(tbody);
  wrap.append(table);
  frag.append(wrap);
  outputEl.replaceChildren(frag);
  lastJsonText = JSON.stringify(parsed.records, null, 2);
}

function renderError(err) {
  const code = err instanceof TabKVError ? err.code : "ERROR";
  const errLine = err instanceof TabKVError && err.line !== null ? err.line : null;
  const linePrefix = errLine !== null ? `Line ${errLine}: ` : "";
  const box = document.createElement("div");
  box.className = "error-box";
  box.textContent = `${code}\n${linePrefix}${err.message}`;
  outputEl.replaceChildren(box);

  renderTabKVHighlighted(highlightEl, inputEl.value, errLine);
  renderGutter(inputEl.value, errLine);

  const payload = { code, line: errLine, message: err.message };
  lastJsonText = JSON.stringify(payload, null, 2);

  badgeEl.textContent = code;
  badgeEl.classList.add("is-error");
  metaEl.textContent = errLine !== null ? `line ${errLine}` : "";
}

function update() {
  try {
    const parsed = parseTabKV(inputEl.value);
    renderTabKVHighlighted(highlightEl, inputEl.value, null);
    renderGutter(inputEl.value, null);

    badgeEl.textContent = "VALID";
    badgeEl.classList.remove("is-error");
    const delimDisplay = JSON.stringify(parsed.schema.delimiter);
    metaEl.textContent = `${parsed.schema.mode} · ${parsed.entries.length} row(s) · ${parsed.schema.common_vars.length} common var(s) · delim ${delimDisplay}`;

    if (currentView === "records") {
      renderJson(parsed.records);
    } else if (currentView === "columnar") {
      renderJson(parsed.columnar);
    } else if (currentView === "schema") {
      renderJson(parsed.schema);
    } else {
      renderTable(parsed);
    }
  } catch (err) {
    renderError(err);
  }
  syncScroll();
}

async function copyText(text, btn, idleLabel) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const tmp = document.createElement("textarea");
    tmp.value = text;
    tmp.style.position = "fixed";
    tmp.style.opacity = "0";
    document.body.append(tmp);
    tmp.select();
    document.execCommand("copy");
    tmp.remove();
  }
  btn.textContent = "Copied";
  setTimeout(() => {
    btn.textContent = idleLabel;
  }, 1200);
}

function applyTheme(theme) {
  if (theme === "auto") {
    document.documentElement.removeAttribute("data-theme");
  } else {
    document.documentElement.setAttribute("data-theme", theme);
  }
  themeBtn.textContent = THEME_LABELS[theme];
  try {
    localStorage.setItem("tabkv-theme", theme);
  } catch {
    // Ignore storage errors in restricted contexts.
  }
}

function initTheme() {
  let saved = "auto";
  try {
    const value = localStorage.getItem("tabkv-theme");
    if (value && THEMES.includes(value)) saved = value;
  } catch {
    saved = "auto";
  }
  applyTheme(saved);
  themeBtn.addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme") || "auto";
    const next = THEMES[(THEMES.indexOf(current) + 1) % THEMES.length];
    applyTheme(next);
  });
}

sampleButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    const key = btn.dataset.sample;
    if (!key || !SAMPLES[key]) return;
    sampleButtons.forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
    inputEl.value = SAMPLES[key];
    inputEl.scrollTop = 0;
    inputEl.scrollLeft = 0;
    outputEl.scrollTop = 0;
    outputEl.scrollLeft = 0;
    update();
  });
});

tabButtons.forEach((btn, idx) => {
  btn.addEventListener("click", () => {
    currentView = btn.dataset.view;
    tabButtons.forEach((b) => b.setAttribute("aria-selected", String(b === btn)));
    outputEl.scrollTop = 0;
    outputEl.scrollLeft = 0;
    update();
  });
  btn.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const delta = e.key === "ArrowRight" ? 1 : -1;
    const target = tabButtons[(idx + delta + tabButtons.length) % tabButtons.length];
    target.focus();
    target.click();
  });
});

inputEl.addEventListener("input", () => {
  sampleButtons.forEach((b) => b.setAttribute("aria-pressed", "false"));
  update();
});
inputEl.addEventListener("scroll", syncScroll);

copyOutputBtn.addEventListener("click", () => copyText(lastJsonText, copyOutputBtn, "Copy JSON"));
copyInputBtn.addEventListener("click", () => copyText(inputEl.value, copyInputBtn, "Copy"));

document.querySelectorAll("[data-copy-target]").forEach((btn) => {
  const idle = btn.textContent;
  btn.addEventListener("click", () => {
    const el = document.getElementById(btn.dataset.copyTarget);
    if (el) copyText(el.textContent, btn, idle);
  });
});

initTheme();
inputEl.value = SAMPLES.columnar;
update();
