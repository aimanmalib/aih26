// A person's answer to the invoice a run sent them: Approve or Reject (POST /api/runs/<id>/decision, once per run).
// Approve sends the staged payment back through the checker with the approval; it lifts only the approval limit,
// so every other rule still applies. Reject holds the invoice with the person's reason.

function el(tag, text = "", cls = "") {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function outcome(person, t) {
  if (person.decision === "reject") return t("person.rejected");
  if (person.status === "paid") return t("person.paid");
  const why = person.checker?.reason;
  return why ? t("person.still_held", { reason: why }) : t("person.nothing_staged");
}

function errorKey(code, has) {
  if (has(`person.error.${code}`)) return `person.error.${code}`;
  return has(`error.${code}`) ? `error.${code}` : "error.network";
}

// box: the panel inside the decision; sum: the run summary; ctx: { t, has, maxReason, onAnswered(body) }.
export function renderPerson(box, sum, ctx) {
  const { t, has } = ctx;
  const answered = sum.person && sum.person.status !== "deciding";
  box.hidden = !sum.awaiting_person && !answered;
  const kept = box.querySelector("textarea")?.value || "";
  if (box.hidden) return box.replaceChildren();
  const title = el("h4", t("person.title"));
  if (answered) {
    box.dataset.state = sum.person.status;
    return box.replaceChildren(title, el("p", outcome(sum.person, t), "person-outcome"));
  }
  box.dataset.state = "open";
  const label = el("label", t("person.reason"));
  label.htmlFor = "person-reason";
  const input = el("textarea");
  Object.assign(input, { id: "person-reason", rows: 2, maxLength: ctx.maxReason, value: kept });
  const err = el("p", "", "error");
  err.hidden = true;
  err.setAttribute("role", "alert");
  const approve = el("button", t("person.approve"), "approve");
  const reject = el("button", t("person.reject"), "reject");
  const buttons = el("div", "", "person-buttons");
  buttons.append(approve, reject);

  async function send(decision) {
    const reason = input.value.trim();
    if (decision === "reject" && !reason) {
      err.textContent = t("person.error.reason_required");
      err.hidden = false;
      return input.focus();
    }
    err.hidden = true;
    approve.disabled = reject.disabled = true;
    let res;
    try {
      res = await fetch(`/api/runs/${sum.run_id}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision, reason }),
      });
    } catch {
      res = null;
    }
    const body = res ? await res.json().catch(() => ({})) : {};
    if (!res || !res.ok) {
      approve.disabled = reject.disabled = false;
      const code = body?.detail?.code || "network";
      const min = Math.ceil((body?.detail?.retry_after || 60) / 60);
      err.textContent = t(errorKey(code, has), { min, max: ctx.maxReason });
      err.hidden = false;
      return;
    }
    ctx.onAnswered(body);
  }
  for (const [b, decision] of [[approve, "approve"], [reject, "reject"]]) {
    b.type = "button";
    b.addEventListener("click", () => send(decision));
  }
  box.replaceChildren(title, el("p", t("person.lede"), "person-lede"), label, input, buttons, err);
}
