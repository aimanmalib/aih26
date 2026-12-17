// Vouch page: starts a run, follows its trace over server-sent events, and moves the slip through the gates.
const $ = (id) => document.getElementById(id);
const VERSION = new URL(import.meta.url).searchParams.get("v") || "0";
const LANGS = ["en", "ms"];
let lang = localStorage.getItem("vouch.lang");
if (!LANGS.includes(lang)) lang = "en";
let dict = {};
let meta = { examples: [], max_input_chars: 4000 };
let source = null;

const t = (key, vars = {}) =>
  (dict[key] ?? key).replace(/\{(\w+)\}/g, (_, k) => (k in vars ? String(vars[k]) : `{${k}}`));

async function loadLang(code) {
  const res = await fetch(`/i18n/${code}.json?v=${VERSION}`);
  dict = await res.json();
  lang = code;
  document.documentElement.lang = code;
  localStorage.setItem("vouch.lang", code);
  document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t(el.dataset.i18n)));
  document.querySelectorAll("[data-i18n-attr]").forEach((el) => {
    const [attr, key] = el.dataset.i18nAttr.split(":");
    el.setAttribute(attr, t(key));
  });
  document.title = t("meta.title");
  updateCount();
  renderSteps();
  refreshResultLabels();
  if ($("form").getAttribute("aria-busy") === "true") busy(true);
}

function updateCount() {
  $("count").textContent = t("input.count", { n: $("input").value.length, max: meta.max_input_chars });
}

function renderExamples() {
  const box = $("examples");
  box.replaceChildren(
    ...meta.examples.map((ex) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "chip";
      b.textContent = ex.vendor;
      b.addEventListener("click", () => {
        $("input").value = ex.text;
        updateCount();
        $("input").focus();
      });
      return b;
    }),
  );
}

function setStage(stage, outcome = "") {
  const line = $("line");
  line.dataset.stage = stage;
  line.dataset.outcome = outcome;
}

function showError(key, vars) {
  const el = $("error");
  el.textContent = t(key, vars);
  el.hidden = false;
}

function short(value, max = 160) {
  if (value == null || value === "") return "";
  const s = typeof value === "string" ? value : JSON.stringify(value);
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

function stepNode(step) {
  const li = document.createElement("li");
  li.className = `step k-${step.kind}${step.error ? " has-error" : ""}`;
  const head = document.createElement("div");
  head.className = "step-head";
  const verb = document.createElement("span");
  verb.className = "verb";
  verb.textContent = t(`trace.${step.kind}`);
  const name = document.createElement("code");
  name.className = "name";
  name.textContent = step.kind === "model" ? step.name.split(":")[0] : step.name;
  const ms = document.createElement("span");
  ms.className = "ms";
  ms.textContent = step.ms ? `${Math.round(step.ms)} ms` : "";
  head.append(verb, name, ms);
  li.append(head);

  const text = step.kind === "model" ? step.output?.text : "";
  if (text) {
    const p = document.createElement("p");
    p.className = "said";
    p.textContent = text;
    li.append(p);
  }
  if (step.kind === "tool" || step.error) {
    const d = document.createElement("details");
    const s = document.createElement("summary");
    s.textContent = step.error ? short(step.error, 120) : short(step.input, 120);
    const pre = document.createElement("pre");
    pre.textContent = JSON.stringify({ input: step.input, output: step.output, error: step.error || undefined }, null, 2);
    d.append(s, pre);
    li.append(d);
  }
  return li;
}

// Steps are kept so a language switch can redraw the trace with the new verbs.
let steps = [];
function renderSteps() {
  $("steps").replaceChildren(...steps.map(stepNode));
}

function onStep(step) {
  $("trace-empty").hidden = true;
  steps.push(step);
  $("steps").append(stepNode(step));
  if (step.kind === "tool") {
    if (step.name === "validate_gstin" || step.name === "get_vendor") setStage("rules");
  }
}

// Models often wrap the decision line and evidence labels in Markdown emphasis; the card shows plain text.
const plain = (text) => (text || "").replace(/\*\*|__/g, "");

function parseDecision(raw) {
  const answer = plain(raw);
  const m = /Decision:[ \t]*(PAY|HOLD|ASK)\b[ \t]*[—–-]?[ \t]*(.*)/i.exec(answer);
  if (!m) return { kind: "none", reason: "", evidence: [] };
  const after = answer.slice(m.index).split("\n").slice(1);
  return {
    kind: m[1].toLowerCase(),
    reason: m[2].trim(),
    evidence: after.map((l) => l.replace(/^[-*•\s]+/, "").trim()).filter(Boolean).slice(0, 4),
  };
}

let lastSummary = null;
function refreshResultLabels() {
  if (lastSummary) renderResult(lastSummary);
}

function renderResult(sum) {
  lastSummary = sum;
  const d = parseDecision(sum.answer);
  const word = { pay: "result.pay", hold: "result.hold", ask: "result.ask", none: "result.none" }[d.kind];
  const r = $("result");
  r.dataset.kind = d.kind;
  $("verdict").textContent = d.reason ? `${t(word)}: ${d.reason}` : t(word);
  $("evidence").replaceChildren(
    ...d.evidence.map((line) => {
      const li = document.createElement("li");
      li.textContent = line;
      return li;
    }),
  );
  $("r-tools").textContent = String(sum.tool_calls);
  $("r-secs").textContent = sum.seconds.toFixed(1);
  $("r-cost").textContent = `$${sum.cost_usd.toFixed(4)}`;
  const statusKey = `status.${sum.status}`;
  const status = statusKey in dict ? t(statusKey) : sum.status;
  $("r-status").textContent = t("result.status", { status });
  r.hidden = false;
  setStage(d.kind === "hold" ? "rules" : "person", d.kind);
}

function busy(on) {
  const b = $("run");
  b.disabled = on;
  b.textContent = t(on ? "input.running" : "input.run");
  $("form").setAttribute("aria-busy", on ? "true" : "false");
}

async function run(ev) {
  ev.preventDefault();
  $("error").hidden = true;
  const text = $("input").value.trim();
  if (!text) return showError("error.empty");
  if (text.length > meta.max_input_chars) return showError("error.too_long", { max: meta.max_input_chars });
  if (source) source.close();
  steps = [];
  $("steps").replaceChildren();
  $("result").hidden = true;
  lastSummary = null;
  busy(true);
  setStage("match");
  let res;
  try {
    res = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ input: text }),
    });
  } catch {
    busy(false);
    setStage("idle");
    return showError("error.network");
  }
  if (!res.ok) {
    busy(false);
    setStage("idle");
    const body = await res.json().catch(() => ({}));
    const code = body?.detail?.code || "network";
    const min = Math.ceil((body?.detail?.retry_after || 60) / 60);
    return showError(`error.${code}`, { max: meta.max_input_chars, min });
  }
  const { events } = await res.json();
  source = new EventSource(events);
  source.addEventListener("step", (e) => onStep(JSON.parse(e.data)));
  source.addEventListener("end", (e) => {
    source.close();
    busy(false);
    renderResult(JSON.parse(e.data));
  });
  source.onerror = () => {
    if (source.readyState === EventSource.CLOSED) {
      busy(false);
      showError("error.network");
    }
  };
}

async function init() {
  meta = await (await fetch("/api/meta")).json();
  $("input").maxLength = meta.max_input_chars;
  await loadLang(lang);
  renderExamples();
  $("input").addEventListener("input", updateCount);
  $("form").addEventListener("submit", run);
  $("lang").addEventListener("click", () => loadLang(lang === "en" ? "ms" : "en"));
  document.body.dataset.ready = "1";
}

init();
