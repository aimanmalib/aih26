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
// Counted words: `<key>.one`, `<key>.other`, … chosen by the language's own plural rules (Malay has only `other`).
const tn = (key, n) => {
  const form = `${key}.${new Intl.PluralRules(lang).select(n)}`;
  return t(form in dict ? form : `${key}.other`, { n });
};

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
  renderPage();
  renderExamples();
  updateCount();
  renderSteps();
  refreshResultLabels();
  if ($("form").getAttribute("aria-busy") === "true") busy(true);
}

const has = (key) => key in dict;
let person = null; // web/person.js: Approve / Reject on a run that sent the invoice to a person
let page = null; // web/page.js, imported with this file's version so a cached copy never outlives a deploy
function renderPage() {
  if (!page) return;
  page.renderToolSwitch($("tool-switch"), meta.switchable_tools || [], t, has);
  page.renderProof($("proof-tables"), t, has);
  page.renderFaq($("faq"), t, has);
  page.renderUnitCost($("unit-cost"), t, lang);
  page.renderVideo($("video"), [$("video-link"), $("video-poster")], meta.video_url);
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
      b.textContent = ex.label ? t(ex.label) : ex.vendor;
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

// Models often wrap the decision line and evidence labels in Markdown emphasis; the page shows plain text.
const plain = (text) => (text || "").replace(/\*\*|__/g, "");

const SVG = "http://www.w3.org/2000/svg";
// Drawn marks for the verifier's verdict: the brand tick for confirm, a cross for reject.
function verdictMark(ok) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("class", "v-mark");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", ok ? "M3 8.5 6.5 12 13 4" : "M4 4l8 8M12 4l-8 8");
  svg.append(path);
  return svg;
}

function verbFor(step) {
  if (step.kind === "verdict") return t(step.name === "CONFIRM" ? "trace.confirm" : "trace.reject");
  if (step.kind === "decision") return t(`trace.person_${step.name}`);
  if (step.kind === "plan") return t(step.output?.revision > 1 ? "trace.replan" : "trace.plan");
  if (step.kind === "memory") return t(`trace.memory_${step.name}`);
  return t(`trace.${step.kind}`);
}

function nameFor(step) {
  if (step.kind === "model") return step.name.split(":")[0];
  if (step.kind === "memory" && step.name === "recall") return tn("trace.notes", step.output?.length || 0);
  if (step.kind === "memory") return "";
  if (["verdict", "plan", "undo", "escalate", "end", "decision"].includes(step.kind)) return "";
  return step.name;
}

function planList(out) {
  const ol = document.createElement("ol");
  ol.className = "plan";
  for (const item of out?.steps || []) {
    const li = document.createElement("li");
    li.dataset.status = item.status;
    li.textContent = item.text;
    ol.append(li);
  }
  return ol;
}

function stepNode(step) {
  const li = document.createElement("li");
  const verdict = step.kind === "verdict" ? (step.name === "CONFIRM" ? " v-confirm" : " v-reject") : "";
  li.className = `step k-${step.kind}${verdict}${step.error ? " has-error" : ""}`;
  const head = document.createElement("div");
  head.className = "step-head";
  if (verdict) head.append(verdictMark(step.name === "CONFIRM"));
  const verb = document.createElement("span");
  verb.className = "verb";
  verb.textContent = verbFor(step);
  const name = document.createElement("code");
  name.className = "name";
  name.textContent = nameFor(step);
  const ms = document.createElement("span");
  ms.className = "ms";
  ms.textContent = step.ms ? `${Math.round(step.ms)} ms` : "";
  head.append(verb, name, ms);
  li.append(head);

  // The planner's reply is shown once, as the plan list; an undo repeats its verdict's reason only when it differs.
  let text = "";
  if (step.kind === "model" && step.role !== "planner") text = plain(step.output?.text);
  else if (step.kind === "verdict") text = step.output;
  else if (step.kind === "decision") text = step.input?.reason;
  else if (step.kind === "undo" || step.kind === "escalate") {
    const said = steps.slice(0, steps.indexOf(step)).reverse().find((s) => s.kind === "verdict")?.output;
    text = step.output?.reason === said ? "" : step.output?.reason;
  } else if (step.kind === "plan" && step.output?.revision > 1) text = step.output?.why;
  if (text) {
    const p = document.createElement("p");
    p.className = "said";
    p.textContent = text;
    li.append(p);
  }
  if (step.kind === "plan") li.append(planList(step.output));
  if (step.kind === "memory" && step.name === "recall" && step.output?.length) {
    const ul = document.createElement("ul");
    ul.className = "notes";
    ul.replaceChildren(
      ...step.output.map((n) => Object.assign(document.createElement("li"), { textContent: noteText(n) })),
    );
    li.append(ul);
  }
  if ((step.kind === "tool" && step.name !== "update_plan") || step.error) {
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

// A note ends "(<reason_code>)" or "(<reason_code>: <detail>)"; the page names the reason in words, not the code.
// Notes written before the code had its own field carry it only in the text, so the text is read for it too.
function noteText(n) {
  const code = n.reason || [...n.text.matchAll(/\(([a-z][a-z0-9_]*)[:)]/g)].pop()?.[1];
  if (!code || !(`reason.${code}` in dict)) return n.text;
  const at = n.text.lastIndexOf(`(${code}`);
  if (at < 0) return n.text;
  return `${n.text.slice(0, at)}(${t(`reason.${code}`)}${n.text.slice(at + code.length + 1)}`;
}

const ROLES = ["planner", "executor", "verifier", "person"];
// A heading opens each stretch of the trace that one role worked; system steps stay inside the stretch.
function roleHead(role) {
  const li = document.createElement("li");
  li.className = `role-head r-${role}`;
  const name = document.createElement("strong");
  name.textContent = t(`role.${role}`);
  const note = document.createElement("span");
  note.textContent = t(`role.${role}.note`);
  li.append(name, note);
  return li;
}

// Steps are kept so a language switch can redraw the trace with the new verbs.
let steps = [];
let lastRole = "";
function nodesFor(step) {
  const out = [];
  if (step.kind === "end") return out; // a role finishing is already shown by the next role's heading
  if (ROLES.includes(step.role) && step.role !== lastRole) {
    lastRole = step.role;
    out.push(roleHead(step.role));
  }
  out.push(stepNode(step));
  return out;
}

function renderSteps() {
  lastRole = "";
  $("steps").replaceChildren(...steps.flatMap(nodesFor));
}

function onStep(step) {
  $("trace-empty").hidden = true;
  steps.push(step);
  $("steps").append(...nodesFor(step));
  if (step.kind === "tool" && (step.name === "validate_gstin" || step.name === "get_vendor")) {
    if (step.role !== "verifier") setStage("rules");
  }
  if (step.role === "verifier") setStage("person");
}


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
  if (sum.verdict === "escalated") {
    // Nothing the executor decided was kept: the verifier (or a limit) handed the invoice to a person.
    const why = [...steps].reverse().find((s) => s.kind === "escalate")?.output?.reason || "";
    Object.assign(d, { kind: "ask", reason: t("result.escalated_reason"), evidence: why ? [why] : [] });
  }
  const answered = sum.person && sum.person.status !== "deciding";
  if (answered) {
    // A person answered: their decision, after the checker ran again, replaces the agents' "ask a person".
    const kind = sum.person.status === "paid" ? "pay" : "hold";
    const said = sum.person.decision === "reject" ? "rejected" : kind === "pay" ? "approved" : "approved_held";
    Object.assign(d, { kind, reason: t(`person.verdict_${said}`) });
  }
  const word = { pay: "result.pay", hold: "result.hold", ask: "result.ask", none: "result.none" }[d.kind];
  const r = $("result");
  r.dataset.kind = d.kind;
  // The model answers "<reason_code>: <detail>": the title names the reason in words, the detail goes below it.
  const coded = /^`?([a-z_]+)`?[ \t]*[:—–-][ \t]*(.*)$/.exec(d.reason);
  const known = coded && `reason.${coded[1]}` in dict;
  const title = known ? t(`reason.${coded[1]}`) : d.reason;
  $("verdict").textContent = title ? `${t(word)}: ${title}` : t(word);
  $("r-detail").textContent = known ? coded[2].trim() : "";
  $("r-detail").hidden = !$("r-detail").textContent;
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
  const check = $("r-check");
  check.hidden = !sum.verdict || sum.verdict === "skipped";
  if (!check.hidden) {
    check.dataset.verdict = sum.verdict;
    check.replaceChildren(verdictMark(sum.verdict === "confirmed"), document.createTextNode(
      t(`result.check_${sum.verdict}`, { n: sum.revisions }),
    ));
  }
  person.renderPerson($("person"), sum, {
    t,
    has,
    maxReason: meta.decision_reason_max_chars || 300,
    onAnswered: (body) => {
      for (const step of body.new_steps || []) onStep(step);
      renderResult(body);
    },
  });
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
  lastRole = "";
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
      body: JSON.stringify({ input: text, tool_off: page.toolOff($("tool-switch")) }),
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
  [page, person] = await Promise.all([import(`./page.js?v=${VERSION}`), import(`./person.js?v=${VERSION}`)]);
  await page.loadResults(VERSION);
  page.showShotsHost($("address"), VERSION);
  await loadLang(lang);
  $("input").addEventListener("input", updateCount);
  $("form").addEventListener("submit", run);
  $("lang").addEventListener("click", () => loadLang(lang === "en" ? "ms" : "en"));
  document.body.dataset.ready = "1";
}

init();
