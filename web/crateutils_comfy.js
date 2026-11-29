// CrateUtils-Comfy: Arm / Disarm / Fire-now buttons and a live status line on the trigger nodes,
// plus the Trigger Manager side panel (every armed trigger, pause / fire / disarm, run history).
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const TRIGGERS = new Set(["CUCScheduler", "CUCFolderWatcher", "CUCFileWatcher", "CUCWebhook", "CUCFolderBatch"]);
const POLL_MS = 3000;
let latest = [];
const panels = new Set();

function graphId() {
  return String(app.graph?.id || app.graph?.extra?.crateutils_comfy_id || "workflow");
}

function keyFor(node) {
  return `${graphId()}:${node.id}`;
}

function toast(severity, summary, detail) {
  const t = app.extensionManager?.toast;
  if (t?.add) t.add({ severity, summary, detail, life: severity === "error" ? 8000 : 4000 });
  else if (severity === "error") alert(`${summary}\n${detail}`);
}

function findApiId(output, node) {
  const own = String(node.id);
  if (output[own]?.class_type === node.comfyClass) return own;
  // inside a subgraph the id is "<path>:<id>"
  const hit = Object.keys(output).find((k) => k.endsWith(`:${own}`) && output[k].class_type === node.comfyClass);
  return hit || null;
}

async function post(path, body) {
  const r = await api.fetchApi(path, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

function statusFor(node) {
  const k = keyFor(node);
  return latest.find((t) => t.key === k);
}

function fmtTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })
               : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function hookUrl(t) {
  return `${location.origin}${api.api_base || ""}${t.hook_path}?token=${encodeURIComponent(t.token || "")}`;
}

function statusText(t) {
  const runs = t.limit ? `${t.fired}/${t.limit} runs` : `${t.fired} runs`;
  if (t.last_error) return `⚠ ${t.last_error}`;
  if (t.done) return `■ Finished, ${runs}`;
  if (t.paused) return `❚❚ Paused, ${runs}`;
  if (t.kind === "schedule") return `● Armed, next ${fmtTime(t.next_at)}, ${runs}`;
  if (t.kind === "batch") return `● Running, ${t.fired}/${t.limit} files queued${t.pending ? `, ${t.pending} to go` : ""}`;
  if (t.kind === "webhook") return `● Listening, ${runs}`;
  if (t.watch_ok === false) return "⚠ Folder unreachable, waiting";
  return `● Watching, ${runs}${t.held ? `, ${t.held} waiting` : ""}`;
}

function label(node) {
  const t = statusFor(node);
  if (!t) return node.comfyClass === "CUCFolderBatch" ? "▶ Start batch" : "▶ Arm (not armed)";
  return `${statusText(t)} (click to ${t.done && node.comfyClass === "CUCFolderBatch" ? "clear" : "disarm"})`.slice(0, 100);
}

function refresh() {
  for (const node of app.graph?._nodes || []) {
    if (!TRIGGERS.has(node.comfyClass) || !node.cuArm) continue;
    const l = label(node);
    if (node.cuArm.label !== l) {
      node.cuArm.label = l;
      node.cuArm.name = l;
      node.setDirtyCanvas?.(true, true);
    }
  }
  for (const p of panels) {
    if (p.isConnected) renderPanel(p);
    else panels.delete(p);
  }
}

async function poll() {
  try {
    const r = await api.fetchApi("/crateutils-comfy/triggers");
    if (r.ok) latest = (await r.json()).triggers || [];
    refresh();
  } catch (_) { /* server restarting */ }
}

async function toggle(node) {
  const key = keyFor(node);
  if (statusFor(node)) {
    await post("/crateutils-comfy/triggers/disarm", { key });
    toast("info", "CrateUtils-Comfy", "Disarmed");
    return poll();
  }
  try {
    const p = await app.graphToPrompt();
    const apiId = findApiId(p.output, node);
    if (!apiId) throw new Error("this node is muted or bypassed, so there is nothing to arm");
    const st = await post("/crateutils-comfy/triggers", { key, node_id: apiId, local_id: String(node.id),
      graph_id: graphId(), title: node.title || "", prompt: p.output, extra_pnginfo: { workflow: p.workflow } });
    let detail = st.summary || "";
    if (st.kind === "webhook") detail += " (URL and token: CrateUtils-Comfy panel in the side bar)";
    toast("success", "CrateUtils-Comfy: armed", detail);
  } catch (e) {
    toast("error", "CrateUtils-Comfy: could not arm", String(e.message || e));
  }
  return poll();
}

async function fireNow(key) {
  try {
    await post("/crateutils-comfy/triggers/fire", { key });
    toast("info", "CrateUtils-Comfy", "Queued a test run");
  } catch (e) {
    toast("error", "CrateUtils-Comfy", e.message);
  }
  setTimeout(poll, 800);
}

// ---------------------------------------------------------------- side panel
function h(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "style") Object.assign(e.style, v);
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null) e.append(k.nodeType ? k : document.createTextNode(String(k)));
  return e;
}

const S = {
  card: { border: "1px solid var(--border-color, #444)", borderRadius: "6px", padding: "8px 10px", margin: "8px 0",
          background: "var(--comfy-menu-bg, transparent)" },
  btn: { padding: "2px 8px", marginRight: "4px", marginTop: "4px", cursor: "pointer", fontSize: "12px",
         background: "var(--comfy-input-bg, #333)", color: "var(--input-text, inherit)",
         border: "1px solid var(--border-color, #555)", borderRadius: "4px" },
  dim: { opacity: "0.7", fontSize: "12px" },
  mono: { fontFamily: "monospace", fontSize: "11px", wordBreak: "break-all" },
};

function button(text, fn, title = "") {
  return h("button", { style: S.btn, title, onclick: async (ev) => { ev.stopPropagation(); await fn(); poll(); } },
    text);
}

function runRow(r) {
  const file = (r.paths || [])[0] ? (r.paths[0].split(/[\\/]/).pop()) : "";
  const out = (r.outputs || [])[0] || "";
  const dur = r.duration != null ? `${r.duration}s` : "";
  const status = r.status === "success" ? "✓" : r.status === "queued" ? "…" : `✗ ${r.status}`;
  return h("tr", { title: r.error || "" },
    h("td", {}, fmtTime(r.time)), h("td", {}, r.index || "test"), h("td", {}, r.event || ""),
    h("td", { style: S.mono }, file), h("td", {}, status), h("td", {}, dur), h("td", { style: S.mono }, out));
}

function card(t) {
  const here = t.graph_id === graphId();
  const kids = [
    h("div", { style: { display: "flex", justifyContent: "space-between", gap: "6px" } },
      h("b", {}, t.title || t.kind), h("span", { style: S.dim }, t.kind + (here ? "" : " · other workflow"))),
    h("div", { style: { margin: "3px 0" } }, statusText(t)),
    h("div", { style: S.dim }, t.summary),
  ];
  if (t.last_fired) kids.push(h("div", { style: S.dim }, `last run ${fmtTime(t.last_fired)}`));
  if (t.kind === "webhook") {
    const url = hookUrl(t);
    kids.push(h("div", { style: { ...S.mono, margin: "4px 0" } }, url),
      button("Copy URL", () => navigator.clipboard.writeText(url).then(() => toast("info", "CrateUtils-Comfy", "URL copied"))),
      button("Copy curl", () => navigator.clipboard.writeText(
        `curl -X POST "${url}" -H "Content-Type: application/json" -d "{\\"text\\": \\"hello\\"}"`)
        .then(() => toast("info", "CrateUtils-Comfy", "curl command copied"))));
  }
  const actions = h("div", {});
  if (!t.done) actions.append(button(t.paused ? "Resume" : "Pause",
    () => post("/crateutils-comfy/triggers/pause", { key: t.key, paused: !t.paused })));
  actions.append(button("Fire now", () => fireNow(t.key), "Queue one test run (not counted)"));
  actions.append(button("Disarm", () => post("/crateutils-comfy/triggers/disarm", { key: t.key })));
  if (here) actions.append(button("Show node", () => {
    const n = app.graph.getNodeById?.(Number(t.local_id)) || app.graph._nodes.find((x) => String(x.id) === t.local_id);
    if (n) { app.canvas.centerOnNode?.(n); app.canvas.selectNode?.(n); }
  }));
  kids.push(actions);
  const runs = (t.runs || []).slice().reverse();
  if (runs.length) {
    kids.push(h("details", {}, h("summary", { style: { cursor: "pointer", ...S.dim } }, `recent runs (${runs.length})`),
      h("table", { style: { width: "100%", fontSize: "11px", borderCollapse: "collapse" } },
        h("tr", { style: S.dim }, ["time", "#", "event", "file", "status", "took", "output"].map((x) => h("th", {
          style: { textAlign: "left" } }, x))),
        runs.map(runRow))));
  }
  return h("div", { style: S.card, "data-key": t.key }, kids);
}

function renderPanel(root) {
  // Rebuilding the whole panel every poll steals scroll, selection and focus; only do it
  // when the data actually changed, and keep the scroll position when it does.
  const sig = JSON.stringify(latest);
  if (root.dataset.cusig === sig) return;
  root.dataset.cusig = sig;
  const top = root.scrollTop;
  const open = new Set([...root.querySelectorAll("details[open]")].map((d) => d.closest("[data-key]")?.dataset.key));
  root.replaceChildren(
    h("div", { style: { padding: "8px" } },
      h("div", { style: { display: "flex", alignItems: "center", justifyContent: "space-between" } },
        h("b", {}, "CrateUtils-Comfy triggers"),
        h("span", {}, button("↻", poll, "Refresh"),
          button("Run log (CSV)", () => { window.open(api.apiURL("/crateutils-comfy/runs.csv"), "_blank"); }),
          latest.length ? button("Disarm all", async () => {
            if (confirm(`Disarm all ${latest.length} triggers?`)) await post("/crateutils-comfy/triggers/disarm", { all: true });
          }) : null)),
      latest.length ? latest.map(card)
        : h("p", { style: S.dim }, "Nothing armed. Add a Task Scheduler, Folder Watcher, File Watcher, Webhook "
            + "Trigger or Folder Batch node and press its Arm / Start button.")));
  for (const k of open) root.querySelector(`[data-key="${CSS.escape(k)}"] details`)?.setAttribute("open", "");
  root.scrollTop = top;
}

app.registerExtension({
  name: "CrateUtilsComfy.Triggers",
  async setup() {
    // A graph without an id (older frontends) gets one, saved with the workflow, so keys stay stable.
    if (app.graph && !app.graph.id) {
      app.graph.extra = app.graph.extra || {};
      app.graph.extra.crateutils_comfy_id = app.graph.extra.crateutils_comfy_id || crypto.randomUUID();
    }
    try {
      app.extensionManager?.registerSidebarTab?.({
        id: "crateutils-comfy-triggers", icon: "pi pi-clock", title: "Triggers", tooltip: "CrateUtils-Comfy Trigger Manager",
        type: "custom",
        render: (el) => { panels.add(el); renderPanel(el); poll(); },
      });
    } catch (e) { console.warn("CrateUtils-Comfy: no side panel", e); }
    setInterval(poll, POLL_MS);
    poll();
  },
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (!TRIGGERS.has(nodeData.name)) return;
    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = created?.apply(this, arguments);
      this.cuArm = this.addWidget("button", label(this), null, () => toggle(this));
      this.cuFire = this.addWidget("button", "Fire now (test run)", null, () => {
        const st = statusFor(this);
        if (!st) return toast("warn", "CrateUtils-Comfy", "Arm the trigger first");
        fireNow(st.key);
      });
      for (const w of [this.cuArm, this.cuFire]) w.serialize = false;
      setTimeout(refresh, 0);
      return r;
    };
    // Deleting the node does not disarm it: switching or reloading workflows also "removes" nodes.
  },
});

// ---------------------------------------------------------------- SVG page node
// The browser draws the page (in the node body and, when the node runs, for the output),
// so the picture on the node and the picture in the graph are the same pixels. The
// server only stores what was drawn: see crateutils_comfy/svgcache.py, which owns the
// key format used here, and comfy_glue.py for the three routes.
const SVG_NODE = "CUCSvgPage";
const INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape";
const SVG_POLL_MS = 1500;
const RENDER_DEBOUNCE_MS = 300;
const SERIF_ALIASES = new Set(["serif", "times", "times new roman", "liberation serif", "dejavu serif"]);
let svgTick = 0;

function svgPathOf(node) {
  const raw = String(node.widgets?.find((w) => w.name === "svg_path")?.value || "");
  return raw.split(/\r?\n/).map((s) => s.trim().replace(/^"|"$/g, "")).find(Boolean) || "";
}

function svgValue(node, name, fallback) {
  const w = node.widgets?.find((x) => x.name === name);
  return w && w.value !== undefined ? w.value : fallback;
}

function slugLabel(label) {
  const s = String(label || "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return s.slice(0, 24) || "x";
}

function bgKey(bg) {
  return { transparent: "transparent", white: "white", "page colour": "page" }[bg] || "transparent";
}

function svgKey(hash, page, label, width, height, background, fonts, fontSig, mapSig) {
  const p = Math.max(1, Math.round(Number(page) || 1));
  const mode = { "as drawn": "f0" }[fonts] || "f0";
  return `v3_${String(hash).slice(0, 16)}_p${p}_l${slugLabel(label)}_${Math.round(Number(width) || 0)}`
    + `x${Math.round(Number(height) || 0)}_${bgKey(background)}_${mode}_${svgFontSig(fontSig)}_m${svgFontSig(mapSig)}`;
}

// Same rule as cache_key() in crateutils_comfy/svgcache.py: eight hex digits, or
// zeroes when no font folder is configured.
function svgFontSig(sig) {
  return String(sig || "").toLowerCase().replace(/[^0-9a-f]/g, "").slice(0, 8).padEnd(8, "0");
}

async function svgSource(path, statOnly) {
  const q = `?path=${encodeURIComponent(path)}${statOnly ? "&stat=1" : ""}`;
  const r = await api.fetchApi(`/crateutils-comfy/svg/source${q}`);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

async function svgUpload(key, png) {
  const r = await api.fetchApi("/crateutils-comfy/svg/render", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key, png }),
  });
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    throw new Error(j.error || `the render could not be saved (HTTP ${r.status})`);
  }
}

function svgParse(text) {
  const doc = new DOMParser().parseFromString(text, "image/svg+xml");
  if (doc.querySelector("parsererror")) throw new Error("this file is not valid SVG");
  // Inkscape pages are <inkscape:page> elements, NOT <g> wrappers. Layers carry
  // inkscape:label too, so filter on the element name or a layer becomes a "page".
  const pages = [...doc.getElementsByTagNameNS("*", "page")]
    .filter((el) => el.namespaceURI === INKSCAPE_NS && el.hasAttribute("width") && el.hasAttribute("height"))
    .map((el) => ({
      label: el.getAttributeNS(INKSCAPE_NS, "label") || "",
      x: Number(el.getAttribute("x")) || 0, y: Number(el.getAttribute("y")) || 0,
      w: Number(el.getAttribute("width")), h: Number(el.getAttribute("height")),
    }))
    .filter((p) => p.w > 0 && p.h > 0);
  if (!pages.length) {  // a plain SVG with no pages: its own viewBox (or size) is the one page
    const root = doc.documentElement;
    const vb = String(root.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
    if (vb.length === 4 && vb[2] > 0 && vb[3] > 0) {
      pages.push({ label: "", x: vb[0], y: vb[1], w: vb[2], h: vb[3] });
    } else {
      const w = parseFloat(root.getAttribute("width")) || 1000;
      const hh = parseFloat(root.getAttribute("height")) || 1000;
      pages.push({ label: "", x: 0, y: 0, w, h: hh });
    }
  }
  const named = doc.getElementsByTagNameNS("*", "namedview")[0];
  return { doc, pages, pageColor: named?.getAttribute("pagecolor") || "" };
}

function svgPage(spec, pages) {
  const label = String(spec.page_label || "").trim();
  if (label) {
    const hit = pages.find((p) => p.label.toLowerCase() === label.toLowerCase());
    if (!hit) throw new Error(`no page labelled "${label}"`);
    return hit;
  }
  const i = Math.min(Math.max(1, Math.round(Number(spec.page) || 1)), pages.length) - 1;
  return pages[i];
}

function withViewBox(text, vb) {
  if (/<svg\b[^>]*\sviewBox="/s.test(text)) {
    return text.replace(/<svg\b([^>]*?)\sviewBox="[^"]*"/s, `<svg$1 viewBox="${vb}"`);
  }
  return text.replace(/<svg\b([^>]*?)(\/?)>/s, `<svg$1 viewBox="${vb}"$2>`);
}

function svgImage(text) {
  const url = URL.createObjectURL(new Blob([text], { type: "image/svg+xml;charset=utf-8" }));
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("the browser could not draw this SVG")); };
    img.src = url;
  });
}

// Width measurement, because document.fonts.check() answers true for fonts that are not
// installed (measured: true for all 25 families tried, 8 of them absent). A family that
// is not installed falls back to the browser's default serif, so "same width as serif"
// is the signal -- except for the fonts that ARE that default, which are allowed below.
//
// This measures the *page*, not the SVG: an SVG drawn through <img> is a separate
// document that cannot see the page's fonts at all (measured: adding a FontFace here
// changes nothing inside the image). So this is only used to explain a family that the
// font folder cannot supply either.
let measureCtx = null;
function svgFamilies(doc) {
  const fams = new Set();
  const add = (v) => String(v || "").split(",").forEach((f) => {
    const n = f.trim().replace(/^["']|["']$/g, "");
    if (n && !["serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "inherit"].includes(n.toLowerCase())) {
      fams.add(n);
    }
  });
  for (const el of doc.querySelectorAll("text, tspan, textPath")) {
    add(el.getAttribute("font-family"));
    add(el.style?.fontFamily);
    for (const m of String(el.getAttribute("style") || "").matchAll(/font-family\s*:\s*([^;}]+)/gi)) add(m[1]);
  }
  for (const st of doc.querySelectorAll("style")) {
    for (const m of String(st.textContent || "").matchAll(/font-family\s*:\s*([^;}]+)/gi)) add(m[1]);
  }
  return fams;
}

function svgSubstituted(family) {
  measureCtx = measureCtx || document.createElement("canvas").getContext("2d");
  const width = (f) => { measureCtx.font = `72px ${f}`; return measureCtx.measureText("Hamburgefonstiv").width; };
  return Math.abs(width(`"${family}"`) - width("serif")) < 0.5 && !SERIF_ALIASES.has(family.toLowerCase());
}

function svgWarnings(doc, text, wanted, index) {
  const out = [];
  const missing = [...wanted].filter((f) => !index.byFamily.has(f.toLowerCase()));
  const substituted = missing.filter((f) => svgSubstituted(f));
  if (substituted.length) {
    const list = substituted.slice(0, 3).join(", ") + (substituted.length > 3 ? "…" : "");
    out.push(index.count
      ? `font not in the font folder and not installed: ${list}`
      : `font substituted: ${list}`);
  }
  if (/device-cmyk\(/.test(text)) out.push("CMYK fills may not match Inkscape");
  return out;
}

// ---------------------------------------------------------------- library fonts
// The browser embeds the font bytes inside the SVG as a data: URI, because an SVG
// drawn through <img> cannot fetch them or see the page's fonts. Only the families
// the document names are embedded: a 136-font library is never inlined wholesale.
let fontPromise = null;
let fontIndexValue = null;
const fontCssCache = new Map();

function svgFontIndex() {
  if (fontPromise) return fontPromise;
  fontPromise = (async () => {
    const empty = { faces: [], byFamily: new Map(), byFile: new Map(), groups: [], count: 0,
                    signature: "", note: "" };
    try {
      const r = await api.fetchApi("/crateutils-comfy/svg/fonts");
      if (!r.ok) return empty;            // an older pack on this instance: keep today's behaviour
      const j = await r.json();
      const faces = j.fonts || [];
      const byFamily = new Map();
      const byFile = new Map();
      for (const f of faces) {
        const family = String(f.family || "").toLowerCase();
        if (family) {
          if (!byFamily.has(family)) byFamily.set(family, []);
          byFamily.get(family).push(f);
        }
        if (f.file) byFile.set(f.file, f);
      }
      return { faces, byFamily, byFile, groups: j.groups || [], count: faces.length,
               signature: j.signature || "", note: j.note || "" };
    } catch (_) {
      return empty;                        // server restarting, or no route yet
    }
  })().then((index) => {
    fontIndexValue = index;
    return index;
  });
  return fontPromise;
}

function svgFontFormat(file) {
  return String(file).toLowerCase().endsWith(".otf") ? "opentype" : "truetype";
}

function svgFontMime(file) {
  return String(file).toLowerCase().endsWith(".otf") ? "font/otf" : "font/ttf";
}

async function svgFontCss(wanted, index) {
  if (!index.count) return "";
  const faces = [];
  for (const family of wanted) {
    const found = index.byFamily.get(family.toLowerCase());
    if (found) faces.push(...found);
  }
  if (!faces.length) return "";
  const cacheKey = index.signature + "|" + faces.map((f) => f.file).sort().join("|");
  if (fontCssCache.has(cacheKey)) return fontCssCache.get(cacheKey);

  const rules = await Promise.all(faces.map(async (f) => {
    try {
      const r = await api.fetchApi(`/crateutils-comfy/svg/font?file=${encodeURIComponent(f.file)}&b64=1`);
      if (!r.ok) return "";
      const b64 = (await r.text()).trim();
      if (!b64) return "";
      const range = f.weight_range ? `${f.weight_range[0]} ${f.weight_range[1]}` : String(f.weight || 400);
      const style = f.italic ? "italic" : "normal";
      const name = String(f.family).replace(/["\\]/g, "");
      return `@font-face{font-family:"${name}";src:url(data:${svgFontMime(f.file)};base64,${b64})`
        + ` format("${svgFontFormat(f.file)}");font-weight:${range};font-style:${style};}`;
    } catch (_) {
      return "";  // one bad file must not cost the others
    }
  }));
  const css = rules.filter(Boolean).join("");
  fontCssCache.set(cacheKey, css);
  return css;
}

// @font-face only: no other rule is injected, so the document's own styles cannot be
// overridden by the embedding. CDATA keeps the CSS safe inside an XML document.
function svgEmbedFonts(text, css) {
  if (!css) return text;
  const block = `<defs><style type="text/css"><![CDATA[${css}]]></style></defs>`;
  return text.replace(/<svg\b[^>]*>/, (tag) => tag + block);
}

// ---------------------------------------------------------------- substitution
// A rule replaces one font family with one face. The replacement is written as a
// private family name ("cuc-...") so it can never collide with a family the
// document still uses, and the face is declared for the whole weight range, so a
// heading at 700 renders that face as itself rather than a synthesised bold.

const FACE_BASE64 = new Map();

async function svgFontBytes(file) {
  if (FACE_BASE64.has(file)) return FACE_BASE64.get(file);
  const r = await api.fetchApi(`/crateutils-comfy/svg/font?file=${encodeURIComponent(file)}&b64=1`);
  const text = r.ok ? (await r.text()).trim() : "";
  FACE_BASE64.set(file, text);
  return text;
}

function svgFaceKey(file) {
  const slug = String(file || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return `cuc-${slug.slice(-40) || "font"}`;
}

function svgMapRules(rules) {
  const star = (rules || []).find((r) => String(r.family || "").trim() === "*") || null;
  const byFamily = new Map();
  for (const r of rules || []) {
    const family = String(r.family || "").trim();
    if (!family || family === "*") continue;
    byFamily.set(family.toLowerCase(), { ...r, family });
  }
  return { star, byFamily, count: byFamily.size + (star ? 1 : 0) };
}

function svgMapCss(map, index) {
  const files = new Map();
  if (map.star) files.set(map.star.file, map.star);
  for (const r of map.byFamily.values()) files.set(r.file, r);
  return Promise.all([...files.values()].map(async (rule) => {
    const b64 = await svgFontBytes(rule.file);
    if (!b64) return "";
    const face = index?.byFile?.get(rule.file);
    const italic = face?.italic ? "italic" : "normal";
    return `@font-face{font-family:"${svgFaceKey(rule.file)}";`
      + `src:url(data:${svgFontMime(rule.file)};base64,${b64}) format("${svgFontFormat(rule.file)}");`
      + `font-weight:1 1000;font-style:${italic};}`;
  })).then((rules) => rules.filter(Boolean).join(""));
}

function svgQuoted(name) {
  return `"${String(name).replace(/["\\]/g, "")}"`;
}

// Returns the family value to write, or null when nothing in it is replaced.
function svgMapFamilyValue(value, map) {
  if (map.star) return svgQuoted(svgFaceKey(map.star.file));
  const parts = String(value || "").split(",");
  let changed = false;
  const out = parts.map((part) => {
    const name = part.trim().replace(/^["']|["']$/g, "");
    const hit = map.byFamily.get(name.toLowerCase());
    if (!hit) return part.trim();
    changed = true;
    return svgQuoted(svgFaceKey(hit.file));
  });
  return changed ? out.join(", ") : null;
}

function svgMapStyleText(css, map) {
  return String(css || "").replace(/font-family\s*:\s*([^;}]+)/gi, (whole, value) => {
    const replaced = svgMapFamilyValue(value, map);
    return replaced === null ? whole : `font-family:${replaced}`;
  });
}

// Rewrites the parsed document in place. Returns the families that were replaced.
function svgRewriteFamilies(doc, map) {
  const used = new Set();
  const note = (value) => {
    if (map.star) { used.add("*"); return; }
    for (const part of String(value || "").split(",")) {
      const name = part.trim().replace(/^["']|["']$/g, "");
      if (map.byFamily.has(name.toLowerCase())) used.add(name.toLowerCase());
    }
  };

  for (const el of doc.querySelectorAll("*")) {
    const attr = el.getAttribute && el.getAttribute("font-family");
    if (attr) {
      note(attr);
      const replaced = svgMapFamilyValue(attr, map);
      if (replaced !== null) el.setAttribute("font-family", replaced);
    }
    const style = el.getAttribute && el.getAttribute("style");
    if (style && /font-family/i.test(style)) {
      const matches = String(style).match(/font-family\s*:\s*([^;}]+)/gi) || [];
      matches.forEach((m) => note(m.split(":")[1]));
      el.setAttribute("style", svgMapStyleText(style, map));
    }
  }
  for (const st of doc.querySelectorAll("style")) {
    const text = st.textContent || "";
    if (/font-family/i.test(text)) {
      (text.match(/font-family\s*:\s*([^;}]+)/gi) || []).forEach((m) => note(m.split(":")[1]));
      st.textContent = svgMapStyleText(text, map);
    }
  }
  return used;
}

function svgMapWarnings(map, families, used) {
  const out = [];
  const named = (f) => [...families].some((x) => x.toLowerCase() === f);
  if (map.star) {
    out.push(`font replaced: every font → ${map.star.face_family || map.star.label}`);
    return out;
  }
  for (const rule of map.byFamily.values()) {
    const target = rule.face_family || rule.label || rule.file;
    out.push(`font replaced: ${rule.family} → ${target}`);
    if (!named(rule.family) && !used.has(rule.family.toLowerCase())) {
      out.push(`nothing in this page uses ${rule.family}`);
    }
  }
  return out;
}

// The same hash as fonts.map_hash() in Python: sorted "family=file" lines, FNV-1a,
// eight hex digits. It has to be synchronous, so no crypto.subtle here.
function svgMapHash(rules) {
  const lines = (rules || [])
    .map((r) => `${String(r.family || "").trim().toLowerCase()}=${r.file || ""}`)
    .sort();
  if (!lines.length) return "00000000";
  let h = 2166136261;
  for (const byte of new TextEncoder().encode(lines.join("\n"))) {
    h ^= byte;
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h.toString(16).padStart(8, "0");
}

// ---------------------------------------------------------------- reading the graph
// The preview draws from the graph the user is looking at, so the map is read from
// the connected nodes rather than from the server. A queued run sends its own map
// in the pending request, and the two agree because they are the same graph.

function svgNodeById(id) {
  if (id == null) return null;
  return (app.graph?._nodes || []).find((n) => String(n.id) === String(id)) || null;
}

function svgLinkOf(linkId) {
  const links = app.graph?.links;
  if (!links || linkId == null) return null;
  let raw = null;
  if (typeof links.get === "function") raw = links.get(linkId);
  else raw = links[linkId];
  if (!raw) return null;
  if (Array.isArray(raw)) return { origin_id: raw[1], origin_slot: raw[2] };
  return raw;
}

function svgLinkedNode(node, inputName) {
  const input = node?.inputs?.find((i) => i.name === inputName);
  if (!input || input.link == null) return null;
  const link = svgLinkOf(input.link);
  return link ? svgNodeById(link.origin_id) : null;
}

function svgFaceByLabel(index, label) {
  const want = String(label || "").trim();
  return (index?.faces || []).find((f) => f.label === want) || null;
}

function svgRulesFromSelect(select, index, depth = 0) {
  if (!select || depth > 8) return [];
  let rules = [];
  const more = svgLinkedNode(select, "more");
  if (more) rules = svgRulesFromSelect(more, index, depth + 1);

  const fontNode = svgLinkedNode(select, "font");
  const face = fontNode ? svgFaceByLabel(index, svgValue(fontNode, "face", "")) : null;
  const text = svgValue(select, "replace", "") || "";
  if (!face) return rules;

  for (const line of String(text).split(/\r?\n/)) {
    const family = line.trim().replace(/^["']|["']$/g, "");
    if (!family) continue;
    rules = rules.filter((r) => r.family.toLowerCase() !== family.toLowerCase());
    rules.push({ family, file: face.file, label: face.label, face_family: face.family });
  }
  return rules;
}

function svgRulesForNode(node, index) {
  return svgRulesFromSelect(svgLinkedNode(node, "font_map"), index);
}

async function svgDraw(spec, source) {
  const src = source || await svgSource(spec.path);
  const { doc, pages, pageColor } = svgParse(src.text);
  const page = svgPage(spec, pages);
  const wantW = Number(spec.width) || 0;
  const wantH = Number(spec.height) || 0;
  let w = wantW > 0 ? wantW : (wantH > 0 ? Math.round(page.w * wantH / page.h) : Math.round(page.w));
  let h = wantH > 0 ? wantH : (wantW > 0 ? Math.round(page.h * wantW / page.w) : Math.round(page.h));
  w = Math.min(16384, Math.max(1, Math.round(w)));
  h = Math.min(16384, Math.max(1, Math.round(h)));

  const wanted = svgFamilies(doc);
  const index = await svgFontIndex();
  const map = svgMapRules(spec.font_map);
  const vb = `${page.x} ${page.y} ${page.w} ${page.h}`;

  let text, css, used = new Set();
  if (map.count) {
    // Substitution needs the parsed document: the family is rewritten wherever it
    // is named (attribute, style attribute, or a class rule), then serialised back.
    used = svgRewriteFamilies(doc, map);
    doc.documentElement.setAttribute("viewBox", vb);
    text = new XMLSerializer().serializeToString(doc);
    css = await svgMapCss(map, index);
    const still = new Set([...wanted].filter((f) => !map.star && !map.byFamily.has(f.toLowerCase())));
    css += await svgFontCss(still, index);
  } else {
    // No map: the original text goes through untouched, exactly as before.
    text = withViewBox(src.text, vb);
    css = spec.fonts === "as drawn" ? await svgFontCss(wanted, index) : "";
  }
  text = svgEmbedFonts(text, css);

  const img = await svgImage(text);
  const canvas = document.createElement("canvas");
  canvas.width = w; canvas.height = h;
  const ctx = canvas.getContext("2d");
  const bg = bgKey(spec.background);
  if (bg !== "transparent") {   // "page" uses the colour Inkscape shows behind the page
    ctx.fillStyle = bg === "page" ? (pageColor || "#ffffff") : "#ffffff";
    ctx.fillRect(0, 0, w, h);
  } else {
    ctx.clearRect(0, 0, w, h);
  }
  ctx.drawImage(img, 0, 0, w, h);
  const warnings = map.count
    ? svgMapWarnings(map, wanted, used).concat(svgWarnings(doc, src.text, stillWantedFor(map, wanted), index))
    : svgWarnings(doc, src.text, wanted, index);
  return { png: canvas.toDataURL("image/png").split(",")[1], w, h, label: page.label,
           warnings, hash: src.hash, fontSig: index.signature, mapSig: svgMapHash(spec.font_map),
           stat: { size: src.size, mtime_ns: src.mtime_ns } };
}

function stillWantedFor(map, wanted) {
  return new Set([...wanted].filter((f) => !map.star && !map.byFamily.has(f.toLowerCase())));
}

function svgBar(node, title, warnings, error) {
  const c = node._cuc;
  if (!c) return;
  c.title.textContent = title.length > 160 ? `${title.slice(0, 160)}…` : title;
  c.title.title = title;  // the full message, however long it is
  c.title.style.color = error ? "#e2807a" : "";
  c.warn.textContent = (warnings || []).join(" · ");
  c.warn.title = (warnings || []).join("\n");
}

function svgSchedule(node) {
  const c = node._cuc;
  if (!c) return;
  clearTimeout(c.timer);
  c.timer = setTimeout(() => renderSvgNode(node), RENDER_DEBOUNCE_MS);
}

async function renderSvgNode(node) {
  const c = node._cuc;
  if (!c) return;
  if (c.busy) { c.again = true; return; }
  const path = svgPathOf(node);
  if (!path) {
    svgBar(node, "no file: type the path of an Inkscape .svg", []);
    c.img.removeAttribute("src");
    c.lastKey = "";
    return;
  }
  c.busy = true;
  try {
    const spec = { path, page: svgValue(node, "page", 1), page_label: svgValue(node, "page_label", ""),
      width: svgValue(node, "width", 0), height: svgValue(node, "height", 0),
      background: svgValue(node, "background", "transparent"),
      fonts: svgValue(node, "fonts", "as drawn") };
    const index = await svgFontIndex();
    spec.font_map = svgRulesForNode(node, index);
    const r = await svgDraw(spec, await svgSource(path));
    c.img.src = `data:image/png;base64,${r.png}`;
    c.aspect = r.h / r.w;
    c.stat = r.stat;
    svgBar(node, `${r.label || `page ${spec.page}`} · ${r.w}×${r.h}`, r.warnings);
    const key = svgKey(r.hash, spec.page, spec.page_label, spec.width, spec.height, spec.background,
      spec.fonts, r.fontSig, r.mapSig);
    if (key !== c.lastKey) {
      await svgUpload(key, r.png);   // warm the server cache, so a run finds this exact page
      c.lastKey = key;
    }
    node.setDirtyCanvas?.(true, true);
  } catch (e) {
    svgBar(node, String(e.message || e).slice(0, 200), [], true);
  } finally {
    c.busy = false;
    if (c.again) { c.again = false; svgSchedule(node); }
  }
}

async function pickSvg(node) {
  const c = node._cuc;
  if (!c || c.picking) return;
  if (node.inputs?.find((i) => i.name === "svg_path")?.link != null) {
    return toast("warn", "CrateUtils-Comfy", "svg_path is connected: disconnect it to pick a file");
  }
  c.picking = true;
  const setLabel = (t) => {
    c.browse.name = t;
    c.browse.label = t;
    node.setDirtyCanvas?.(true, true);
  };
  setLabel("Waiting for the file dialog…");
  try {
    const r = await api.fetchApi("/crateutils-comfy/svg/pick", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ start_at: svgPathOf(node) }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
    if (j.cancelled || !j.path) return;
    if (j.allowed === false) {
      if (!confirm(`${j.folder} is not in CrateUtils-Comfy's allowed folders. Allow it?`)) {
        return toast("info", "CrateUtils-Comfy",
          "Not allowed: add the folder to allowed_folders when you want to use that file");
      }
      const a = await api.fetchApi("/crateutils-comfy/svg/allow", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ folder: j.folder }),
      });
      const aj = await a.json().catch(() => ({}));
      if (!a.ok) throw new Error(aj.error || `HTTP ${a.status}`);
      toast("success", "CrateUtils-Comfy", `Allowed ${j.folder}`);
    }
    const w = node.widgets?.find((x) => x.name === "svg_path");
    w.value = j.path;
    w.callback?.(j.path);
    node.setDirtyCanvas?.(true, true);
  } catch (e) {
    toast("error", "CrateUtils-Comfy: could not pick a file", String(e.message || e));
  } finally {
    c.picking = false;
    setLabel("Browse for .svg…");
  }
}

function attachSvg(node) {
  const el = document.createElement("div");
  el.style.cssText = "display:flex;flex-direction:column;width:100%;height:100%;overflow:hidden;"
    + "pointer-events:none;gap:2px";
  const title = document.createElement("div");
  title.style.cssText = "font-size:11px;opacity:0.8;white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
  title.textContent = "no file";
  const warn = document.createElement("div");
  warn.style.cssText = "font-size:10px;color:#e8a33d;white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
  const img = document.createElement("img");
  img.style.cssText = "flex:1 1 auto;width:100%;min-height:0;object-fit:contain;display:block";
  img.alt = "";
  el.append(title, warn, img);

  // A normal button widget, so it sits under the inputs and stays out of widgets_values.
  // It opens the Windows Open dialog on the machine running ComfyUI and returns a real
  // path: a browser's own file picker only gives bytes, and then saving in Inkscape
  // would not repaint this node.
  const browse = node.addWidget("button", "Browse for .svg…", null, () => pickSvg(node));
  // Keep the button's slot in widgets_values on every frontend version. 1.51 writes a null
  // placeholder for a widget with serialize = false and 1.55 omits it entirely, so a workflow
  // saved on one instance would shift page / size when opened on the other. options.serialize
  // still keeps it out of the API prompt, so ComfyUI never sees it.
  browse.serialize = true;
  browse.options = browse.options || {};
  browse.options.serialize = false;
  // addWidget appends; move it up so it reads as part of the path box, not as a seventh input.
  const from = node.widgets.indexOf(browse);
  const pathAt = node.widgets.findIndex((w) => w.name === "svg_path");
  if (from > 0 && pathAt >= 0 && from !== pathAt + 1) {
    node.widgets.splice(from, 1);
    node.widgets.splice(pathAt + 1, 0, browse);
  }

  const widget = node.addDOMWidget("svg_preview", "svg_preview", el, {
    serialize: false, afterResize: () => node.setDirtyCanvas?.(true, true),
  });
  widget.serialize = false;          // not in the workflow JSON (svg_path already is)
  widget.options.serialize = false;  // not in the API prompt
  node._cuc = { el, img, title, warn, browse, picking: false, aspect: 0.75, lastKey: "", stat: null,
    busy: false, again: false, timer: 0 };
  widget.computeLayoutSize = () => {
    const width = (node.size?.[0] || 320) - 20;
    return { minHeight: Math.max(120, Math.round(width * (node._cuc?.aspect || 0.75)) + 26), minWidth: 160 };
  };

  for (const name of ["svg_path", "page", "page_label", "width", "height", "background", "fonts"]) {
    const w = node.widgets?.find((x) => x.name === name);
    if (!w) continue;
    const cb = w.callback;
    w.callback = function (...args) {
      const r = cb?.apply(this, args);
      svgSchedule(node);
      return r;
    };
  }
  // Room for the picture without shrinking the inputs the user needs to reach.
  setTimeout(() => {
    if (node.size[0] < 340 || node.size[1] < 360) node.setSize([Math.max(node.size[0], 340), Math.max(node.size[1], 360)]);
    svgSchedule(node);
  }, 0);
}

async function svgPollPending() {
  const r = await api.fetchApi("/crateutils-comfy/svg/pending");
  if (!r.ok) return;
  const { requests } = await r.json();
  for (const req of requests || []) {
    try {
      const drawn = await svgDraw(req);
      await svgUpload(req.key, drawn.png);
    } catch (e) {
      console.warn("CrateUtils-Comfy: could not draw", req.path, e);
    }
  }
}

function svgNodes() {
  return (app.graph?._nodes || []).filter((n) => n && n.comfyClass === SVG_NODE && n._cuc);
}

function svgRedrawAll() {
  for (const n of svgNodes()) svgSchedule(n);
}

async function svgPollSources() {
  for (const node of svgNodes()) {
    const path = svgPathOf(node);
    if (!path) continue;
    try {
      const st = await svgSource(path, true);
      const prev = node._cuc.stat;
      if (!prev || prev.size !== st.size || prev.mtime_ns !== st.mtime_ns) {
        node._cuc.stat = { size: st.size, mtime_ns: st.mtime_ns };
        if (prev) svgSchedule(node);  // changed on disk: repaint (a first look happens in renderSvgNode)
      }
    } catch (_) { /* the file moved while being saved; the next poll will see it */ }
  }
}

app.registerExtension({
  name: "CrateUtilsComfy.SvgPage",
  async setup() {
    setInterval(async () => {
      if (document.hidden) return;
      try { await svgPollPending(); } catch (_) { /* server restarting */ }
      if (svgTick++ % 2) return;
      try { await svgPollSources(); } catch (_) { /* server restarting */ }
    }, SVG_POLL_MS);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) svgPollPending().catch(() => {});
    });
  },
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== SVG_NODE) return;
    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = created?.apply(this, arguments);
      attachSvg(this);
      return r;
    };
    // Widget values are restored before onConfigure runs, so the picture is drawn from
    // the saved path here; doing it in onNodeCreated would leave a reloaded node blank.
    const configured = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const r = configured?.apply(this, arguments);
      setTimeout(() => svgSchedule(this), 0);
      return r;
    };
    const removed = nodeType.prototype.onRemoved;
    nodeType.prototype.onRemoved = function () {
      if (this._cuc) clearTimeout(this._cuc.timer);
      this._cuc = null;
      return removed?.apply(this, arguments);
    };
  },
});

// ---------------------------------------------------------------- font nodes
// Font picks a face and shows it; Font Select says which families it replaces.
// Both bodies are drawn by the browser with the font's own bytes, so the preview
// is the face the render will use, not a system approximation.
const FONT_NODE = "CUCFont";
const FONT_SELECT_NODE = "CUCFontSelect";
const FONT_SAMPLE = "Hamburgefonstiv";

function fontBar(node, title, detail) {
  const c = node._cuf;
  if (!c) return;
  c.title.textContent = title;
  c.title.title = title;
  c.detail.textContent = detail || "";
  c.detail.title = detail || "";
}

async function renderFontNode(node) {
  const c = node._cuf;
  if (!c) return;
  if (c.busy) { c.again = true; return; }
  c.busy = true;
  try {
    const label = svgValue(node, "face", "");
    const index = await svgFontIndex();
    const face = svgFaceByLabel(index, label);
    if (!face) {
      fontBar(node, label || "no font", index.count ? "not in the font folder" : (index.note || ""));
      c.img.removeAttribute("src");
      return;
    }
    const b64 = await svgFontBytes(face.file);
    if (!b64) throw new Error(`${face.label} could not be read from the font folder`);
    const css = `@font-face{font-family:"cuc-preview";`
      + `src:url(data:${svgFontMime(face.file)};base64,${b64}) format("${svgFontFormat(face.file)}");`
      + `font-weight:1 1000;font-style:${face.italic ? "italic" : "normal"};}`;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="900" height="260" viewBox="0 0 900 260">`
      + `<style><![CDATA[${css}]]></style><rect width="900" height="260" fill="#ffffff"/>`
      + `<text x="24" y="120" font-family="cuc-preview" font-size="88" fill="#111111">${FONT_SAMPLE}</text>`
      + `<text x="24" y="200" font-family="cuc-preview" font-size="52" fill="#555555">Aa Bb Cc 0123</text>`
      + `</svg>`;
    const img = await svgImage(svg);
    const canvas = document.createElement("canvas");
    canvas.width = 900; canvas.height = 260;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(img, 0, 0, 900, 260);
    c.img.src = canvas.toDataURL("image/png");
    c.aspect = 260 / 900;
    fontBar(node, face.label, `${face.weight}${face.italic ? " italic" : ""}`
      + (face.weight_range ? ` · ${face.weight_range[0]}–${face.weight_range[1]}` : ""));
    node.setDirtyCanvas?.(true, true);
  } catch (e) {
    fontBar(node, String(e.message || e).slice(0, 120), "");
  } finally {
    c.busy = false;
    if (c.again) { c.again = false; fontSchedule(node); }
  }
}

function fontSchedule(node) {
  const c = node._cuf;
  if (!c) return;
  clearTimeout(c.timer);
  c.timer = setTimeout(() => renderFontNode(node), RENDER_DEBOUNCE_MS);
}

// The dropdown is a canvas widget, so its menu is a LiteGraph ContextMenu, not a
// <select>; that means no <optgroup>, but a ContextMenu does support submenus. The
// groups come from the server (the font library's own catalog.json), so a font in a
// second folder and one the catalog has never seen both land somewhere sensible.
function fontMenuClass() {
  const LG = window.LiteGraph || window.comfyAPI?.litegraph?.LiteGraph;
  return LG && typeof LG.ContextMenu === "function" ? LG.ContextMenu : null;
}

function openFontMenu(widget, node, event, canvas, index) {
  const Menu = fontMenuClass();
  if (!Menu || !index || !index.groups.length) return false;

  const pick = (choice) => {
    const value = typeof choice === "string" ? choice : choice?.value;
    if (value === undefined || value === null) return;
    widget.setValue?.(value, { e: event, node, canvas });
    if (widget.value !== value) widget.value = value;
    widget.callback?.(value);
    fontSchedule(node);
    svgRedrawAll();
  };

  const items = [];
  const current = String(widget.value || "");
  if (current) items.push({ content: `✓ ${current}`, value: current });
  for (const group of index.groups) {
    const label = `${group.label} (${group.fonts.length})`;
    items.push({
      content: label,
      has_submenu: true,
      submenu: {
        title: group.label,
        options: group.fonts.map((f) => ({ content: f, value: f })),
        callback: pick,
      },
    });
  }
  const menu = new Menu(items, { event, className: "dark", callback: pick });
  return Boolean(menu);
}

function attachFontMenu(widget, node) {
  const original = typeof widget.onClick === "function" ? widget.onClick.bind(widget) : null;
  widget.onClick = function (opts) {
    try {
      const { e } = opts || {};
      const width = widget.width || node.size?.[0] || 320;
      const x = e && e.canvasX != null && node?.pos ? e.canvasX - node.pos[0] : null;
      // the left and right strips still step through the list, as before
      if (x != null && (x < 40 || x > width - 40)) return original ? original(opts) : undefined;
      if (fontIndexValue && openFontMenu(widget, node, e, opts?.canvas, fontIndexValue)) return undefined;
    } catch (err) {
      console.warn("CrateUtils-Comfy: grouped font menu unavailable, using the plain list", err);
    }
    return original ? original(opts) : undefined;
  };
}

function attachFont(node) {
  const el = document.createElement("div");
  el.style.cssText = "display:flex;flex-direction:column;width:100%;height:100%;overflow:hidden;"
    + "pointer-events:none;gap:2px";
  const title = document.createElement("div");
  title.style.cssText = "font-size:11px;opacity:0.85;white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
  title.textContent = "no font";
  const detail = document.createElement("div");
  detail.style.cssText = "font-size:10px;opacity:0.6;white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
  const img = document.createElement("img");
  img.style.cssText = "flex:1 1 auto;width:100%;min-height:0;object-fit:contain;display:block";
  img.alt = "";
  el.append(title, detail, img);

  const widget = node.addDOMWidget("font_preview", "font_preview", el, {
    serialize: false, afterResize: () => node.setDirtyCanvas?.(true, true),
  });
  widget.serialize = false;
  widget.options.serialize = false;
  node._cuf = { el, img, title, detail, aspect: 0.29, busy: false, again: false, timer: 0 };
  widget.computeLayoutSize = () => {
    const width = (node.size?.[0] || 320) - 20;
    return { minHeight: Math.max(90, Math.round(width * (node._cuf?.aspect || 0.29)) + 30), minWidth: 160 };
  };

  const face = node.widgets?.find((w) => w.name === "face");
  if (face) {
    attachFontMenu(face, node);
    const cb = face.callback;
    face.callback = function (...args) {
      const r = cb?.apply(this, args);
      fontSchedule(node);
      svgRedrawAll();       // an SVG page using this font must repaint too
      return r;
    };
  }
  svgFontIndex();           // so the grouped menu is ready on the first click
  setTimeout(() => {
    if (node.size[0] < 320 || node.size[1] < 300) {
      node.setSize([Math.max(node.size[0], 320), Math.max(node.size[1], 300)]);
    }
    fontSchedule(node);
  }, 0);
}

function attachFontSelect(node) {
  const el = document.createElement("div");
  el.style.cssText = "font-size:10px;opacity:0.7;padding:2px 4px;white-space:normal;word-break:break-word";
  el.textContent = "Point svg_path at an SVG to list the fonts it uses";
  const widget = node.addDOMWidget("families", "families", el, { serialize: false });
  widget.serialize = false;
  widget.options.serialize = false;
  node._cus = { el, timer: 0 };

  for (const name of ["replace", "svg_path"]) {
    const w = node.widgets?.find((x) => x.name === name);
    if (!w) continue;
    const cb = w.callback;
    w.callback = function (...args) {
      const r = cb?.apply(this, args);
      if (name === "svg_path") selectSchedule(node);
      else svgRedrawAll();
      return r;
    };
  }
  const fontInput = node.inputs?.find((i) => i.name === "font");
  if (fontInput) {
    const connected = node.onConnectionsChange;
    node.onConnectionsChange = function (...args) {
      const r = connected?.apply(this, args);
      selectSchedule(node);
      svgRedrawAll();
      return r;
    };
  }
  setTimeout(() => selectSchedule(node), 0);
}

function selectSchedule(node) {
  const c = node._cus;
  if (!c) return;
  clearTimeout(c.timer);
  c.timer = setTimeout(() => updateSelectHint(node), RENDER_DEBOUNCE_MS);
}

async function updateSelectHint(node) {
  const c = node._cus;
  if (!c) return;
  const path = String(svgValue(node, "svg_path", "") || "").split(/\r?\n/).map((s) => s.trim()).find(Boolean);
  if (!path) {
    c.el.textContent = "Point svg_path at an SVG to list the fonts it uses";
    return;
  }
  try {
    const src = await svgSource(path);
    const { doc } = svgParse(src.text);
    const families = [...svgFamilies(doc)].sort((a, b) => a.localeCompare(b));
    c.el.textContent = families.length
      ? `This SVG uses: ${families.join(", ")}`
      : "This SVG names no font family";
  } catch (e) {
    c.el.textContent = String(e.message || e).slice(0, 160);
  }
}

app.registerExtension({
  name: "CrateUtilsComfy.Fonts",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== FONT_NODE && nodeData.name !== FONT_SELECT_NODE) return;
    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = created?.apply(this, arguments);
      if (nodeData.name === FONT_NODE) attachFont(this);
      else attachFontSelect(this);
      return r;
    };
    const configured = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const r = configured?.apply(this, arguments);
      if (nodeData.name === FONT_NODE) setTimeout(() => fontSchedule(this), 0);
      else setTimeout(() => selectSchedule(this), 0);
      return r;
    };
    const removed = nodeType.prototype.onRemoved;
    nodeType.prototype.onRemoved = function () {
      if (this._cuf) clearTimeout(this._cuf.timer);
      if (this._cus) clearTimeout(this._cus.timer);
      this._cuf = null;
      this._cus = null;
      return removed?.apply(this, arguments);
    };
  },
});
