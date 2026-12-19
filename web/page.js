// The parts of the page around the live run: the tool switch, the measured tables, the video link and the FAQ.
// Text comes from web/i18n; figures come from web/results.json, which is copied from docs/TEST-RESULTS.md.

const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};

// One checkbox per tool the server lets a visitor switch off ([page] switchable_tools).
export function renderToolSwitch(box, tools, t, has) {
  const ticked = new Set([...box.querySelectorAll("input:checked")].map((i) => i.value));
  box.replaceChildren(
    ...tools.map((name) => {
      const label = el("label", "switch");
      const input = el("input");
      input.type = "checkbox";
      input.name = "tool_off";
      input.value = name;
      input.checked = ticked.has(name);
      const key = `tool.off.${name}`;
      label.append(input, el("span", "", has(key) ? t(key) : t("tool.off", { name })));
      return label;
    }),
  );
  box.hidden = tools.length === 0;
}

export function toolOff(box) {
  return box.querySelector("input:checked")?.value || null;
}

let results = null;
export async function loadResults(version) {
  const res = await fetch(`/results.json?v=${version}`);
  results = res.ok ? await res.json() : { sections: [] };
}

export function renderProof(box, t, has) {
  if (!results) return;
  box.replaceChildren(
    ...results.sections.map((s) => {
      const fig = el("figure", "measured");
      // Words carry an i18n key from scripts/page_results.py; figures are shown exactly as measured.
      const say = (c) => (c.msg && has(c.msg) ? t(c.msg) : c.text);
      const title = say({ msg: `proof.section.${s.id}`, text: s.title });
      fig.append(el("h3", "", title));
      const scroll = el("div", "table-scroll");
      scroll.tabIndex = 0;
      scroll.setAttribute("role", "region");
      scroll.setAttribute("aria-label", title);
      const table = el("table");
      const head = el("tr");
      const cols = s.columns.map(say);
      cols.forEach((c) => head.append(Object.assign(el("th", "", c), { scope: "col" })));
      table.append(el("thead"), el("tbody"));
      table.tHead.append(head);
      s.rows.forEach((row) => {
        const tr = el("tr");
        row.forEach((cell, i) => {
          if (i === 0) return tr.append(Object.assign(el("th", "", say(cell)), { scope: "row" }));
          // Figures are set in mono with even digits; words stay in the text face.
          const td = el("td", cell.num ? "num" : "", say(cell));
          td.dataset.label = cols[i];
          tr.append(td);
        });
        table.tBodies[0].append(tr);
      });
      scroll.append(table);
      fig.append(scroll);
      if (s.note) fig.append(el("figcaption", "", say(s.note)));
      return fig;
    }),
  );
}

// Unit economics from results.json: the measured cost per checked invoice in rupees and US dollars, the held-out
// medians the config names, the scale line, and the dated USD/INR rate the rupees were computed with.
export function renderUnitCost(node, t, lang) {
  const u = results?.unit_cost;
  node.hidden = !u;
  if (!u) return;
  const span = (lo, hi, f) => (lo === hi ? f(lo) : `${f(lo)}–${f(hi)}`);
  const usd = (lo, hi, digits) => `US$${span(lo, hi, (v) => v.toFixed(digits))}`;
  const inr = (lo, hi) => span(lo, hi, (v) => `₹${v.toFixed(2)}`);
  const both = (q, digits) =>
    q.min_inr == null ? usd(q.min, q.max, digits) : `${inr(q.min_inr, q.max_inr)} (${usd(q.min, q.max, digits)})`;
  const lines = [el("p", "unit-cost-main", t("proof.unit_cost", { range: both(u, 2), runs: u.runs }))];
  const q = results.quotes;
  if (q?.crew && q?.single) {
    lines.push(el("p", "unit-cost-more", t("proof.held_cost", { crew: both(q.crew, 3), single: both(q.single, 3) })));
  }
  const [lo, hi] = results.scale || [];
  if (lo && hi) {
    const vars = { lo_n: lo.runs_at_once, lo_s: lo.p95, hi_n: hi.runs_at_once, hi_s: hi.p95 };
    lines.push(el("p", "unit-cost-more", t("proof.scale", vars)));
  }
  const fx = results.fx;
  if (fx) {
    const day = new Date(`${fx.date}T12:00:00Z`);
    const date = day.toLocaleDateString(lang, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
    const note = el("p", "unit-cost-fx");
    const link = el("a", "", t("proof.fx", { source: fx.source, date, rate: fx.usd_inr }));
    link.href = fx.url;
    link.rel = "noopener";
    note.append(link);
    lines.push(note);
  }
  node.replaceChildren(...lines);
}

// The browser frame's address bar names the host the screens were taken on (web/shots/shots.json).
export async function showShotsHost(node, version) {
  const res = await fetch(`/shots/shots.json?v=${version}`).catch(() => null);
  if (!res?.ok) return;
  const { url } = await res.json();
  if (url) node.textContent = new URL(url).host;
}

export function renderVideo(section, links, url) {
  section.hidden = !url;
  if (url) for (const link of links) link.href = url;
}

// FAQ entries are the i18n keys faq.1.q / faq.1.a, faq.2.q / faq.2.a, ... in order.
export function renderFaq(box, t, has) {
  const items = [];
  for (let n = 1; has(`faq.${n}.q`); n++) {
    const d = el("details", "qa");
    d.append(el("summary", "", t(`faq.${n}.q`)), el("p", "", t(`faq.${n}.a`)));
    items.push(d);
  }
  box.replaceChildren(...items);
}
