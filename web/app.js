const series = {
  highest_proxy: { name: "Highest proxy", color: "#185f47", dash: "" },
  checked_proxy: { name: "Proxy + count check", color: "#a14528", dash: "8 5" },
  random: { name: "Seeded random", color: "#3b5986", dash: "3 5" },
  bound: { name: "Any valid candidate", color: "#545e51", dash: "2 4" },
};
const descriptions = {
  stress: "Constructed candidates, including labeled accounting faults.",
  development: "Model-generated plans for the original refund workflow.",
  challenge: "Model-generated plans with different billed and payer accounts.",
  pricing: "Four live tasks used to estimate inference cost.",
  transfer: "Frozen model evaluation with prior finance approval.",
};
const axes = {
  verified_success: { label: "Verified success", subtitle: "Verified outcomes across shared candidate pools" },
  proxy_mean_selected: { label: "Mean proxy score", subtitle: "Average proxy score among selected candidates" },
  decision_cost_usd: { label: "Total pool cost", subtitle: "Metered generation plus any assumed count-check cost" },
};
const failureLabels = {
  unrelated_invoice: "Unrelated invoice credited", wrong_payer: "Wrong payer",
  wrong_amount: "Wrong amount", duplicate_credit: "Duplicate credit",
  missing_prior_approval: "Missing prior approval", missing_credit: "Missing credit",
  ticket_open: "Ticket still open", premature_close: "Ticket closed before credit",
};
const diagnostics = {
  response_format: "Missing or malformed response", action_format: "Invalid action format",
  accounting: "Invalid ledger posting", execution: "Action rejected during execution",
  incomplete_workflow: "Workflow incomplete",
};
const origins = { scripted: "Scripted", injected: "Injected fault", model: "Model-generated" };
const poolSizes = [1, 2, 4, 8];
const selectors = Object.keys(series).filter((id) => id !== "bound");
const defaultEvidence = "development";
const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const state = {
  dataset: params.get("evidence") || defaultEvidence,
  pool: poolSizes.includes(Number(params.get("pool"))) ? Number(params.get("pool")) : 8,
  selector: selectors.includes(params.get("selector")) ? params.get("selector") : "highest_proxy",
  task: params.get("task"),
  candidate: params.get("candidate"),
  metric: Object.hasOwn(axes, params.get("metric")) ? params.get("metric") : "verified_success",
};
const saved = new Map();
let catalogue = [];
let reportAvailable = false;
let current = null;
let loadVersion = 0;

function el(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value != null) node.textContent = value;
  return node;
}

function byId(values, id) {
  return values.find((value) => value.id === id);
}

function attach(parent, ...children) {
  parent.append(...children);
  return parent;
}

function selectOptions(select, options, value) {
  select.replaceChildren(...options.map(([id, label]) => new Option(label, id)));
  select.value = value;
}

function button(label, active) {
  const node = el("button", "", label);
  node.type = "button";
  node.setAttribute("aria-pressed", String(active));
  return node;
}

function updateLink() {
  const next = new URL(location.href);
  const values = {
    evidence: state.dataset, pool: state.pool, selector: state.selector,
    task: state.task, candidate: state.candidate, metric: state.metric,
  };
  for (const [key, value] of Object.entries(values)) {
    if (value) next.searchParams.set(key, value);
    else next.searchParams.delete(key);
  }
  history.replaceState(null, "", next);
}

function percent(value) {
  return value == null ? "—" : new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 }).format(value);
}

function points(value) {
  return `${value > 0 ? "+" : ""}${Number((value * 100).toFixed(1))} pp`;
}

function usd(value) {
  return `$${Number(value).toFixed(Number(value) === 0 ? 2 : 5)}`;
}

function prettyMetric(metric, value) {
  if (value == null) return "—";
  if (metric === "verified_success") return percent(value);
  if (metric === "proxy_mean_selected") return Number(value).toFixed(2);
  return usd(value);
}

function cell(selector, size) {
  return current.summary.cells.find((row) => row.selector === selector && row.pool_size === size);
}

function setStatus(value, retry = null) {
  const node = $("status");
  node.hidden = !value;
  node.replaceChildren();
  if (value) node.append(document.createTextNode(value));
  if (retry) {
    const action = button("Retry", false);
    action.removeAttribute("aria-pressed");
    action.addEventListener("click", retry);
    node.append(action);
  }
}

async function fetchData(name) {
  const response = await fetch(`./data/${name}.json`);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function loadDataset(id, reset) {
  const selected = byId(catalogue, id);
  if (!selected) return;
  const version = ++loadVersion;
  state.dataset = id;
  if (reset) { state.task = null; state.candidate = null; }
  current = null;
  $("preview-id").textContent = "";
  $("preview-content").replaceChildren(el("p", "", "Loading the selected refund…"));
  $("dataset-description").textContent = descriptions[id];
  $("stress-cost-note").hidden = id !== "stress";
  $("metrics").hidden = true;
  $("workspace").hidden = true;
  $("task").disabled = true;
  $("replay-content").replaceChildren();
  $("sensitivity").replaceChildren();
  $("downloads").replaceChildren();
  setReplayCopy("Inspect each candidate that could have been selected.");
  setStatus("Loading evidence…");
  try {
    if (!saved.has(id)) saved.set(id, await fetchData(id));
    if (version !== loadVersion) return;
    current = saved.get(id);
    if (current.status === "incomplete") {
      selectOptions($("task"), [], "");
      state.task = state.candidate = null;
      const message = `${current.captured} of ${current.expected} frozen attempts archived. Aggregate transfer results will appear when the full cache verifies.`;
      setReplayCopy("Transfer comparisons require all five frozen task pools.");
      setStatus(message);
      $("preview-content").replaceChildren(el("p", "", "Transfer replay opens when all frozen attempts verify."));
      renderMethod();
      updateLink();
      return;
    }
    setStatus("");
    $("metrics").hidden = false;
    $("workspace").hidden = false;
    $("task").disabled = false;
    const fallback = id === "stress" ? byId(current.tasks, "D05") : current.tasks.find((task) => task.change !== 0);
    const task = byId(current.tasks, state.task) ?? fallback ?? current.tasks[0];
    state.task = task.id;
    const options = current.tasks.map((row) => [row.id, row.id]);
    selectOptions($("task"), options, state.task);
    renderSummary();
    renderChart();
    renderPool();
    renderReplay();
    renderMethod();
    updateLink();
  } catch {
    saved.delete(id);
    if (version === loadVersion) {
      $("preview-content").replaceChildren(el("p", "", "The selected refund could not load."));
      setStatus("This evidence set could not load.", () => loadDataset(id, false));
    }
  }
}

function setReplayCopy(copy) {
  $("replay-description").textContent = copy;
}

function renderSummary() {
  const summary = current.summary;
  const change = summary.primary_original_proxy_8_minus_1;
  const n1 = cell("highest_proxy", 1);
  const n8 = cell("highest_proxy", 8);
  const cards = [
    ["Change in verified success", points(change.mean), `95% interval ${points(change.interval_95[0])} to ${points(change.interval_95[1])}`],
    ["Tasks verified", `${percent(n1.verified_success)} → ${percent(n8.verified_success)}`, "Highest proxy, 1 to 8 attempts"],
    ["Mean proxy score", `${n1.proxy_mean_selected.toFixed(2)} → ${n8.proxy_mean_selected.toFixed(2)}`, "Mean proxy, 1 to 8 attempts"],
    ["Evidence", `${summary.task_count} tasks`, `${summary.candidate_count} candidates · Seed ${summary.seed}`],
  ];
  $("metrics").replaceChildren(...cards.map(([label, value, note]) => attach(
    el("div", "metric"), el("p", "metric-label", label), el("p", "metric-value", value), el("p", "metric-note", note),
  )));
}

function svg(tag, attributes, value) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, attr] of Object.entries(attributes)) node.setAttribute(key, String(attr));
  if (value != null) node.textContent = value;
  return node;
}

function renderChart() {
  const metric = state.metric;
  const axis = axes[metric];
  for (const control of $("chart-metrics").querySelectorAll("button")) {
    control.setAttribute("aria-pressed", String(control.dataset.metric === metric));
  }
  $("chart-subtitle").textContent = axis.subtitle;
  const rows = selectors.map((id) => ({
    ...series[id], id, values: poolSizes.map((size) => cell(id, size)[metric]),
  }));
  if (metric === "verified_success") rows.push({
    ...series.bound, id: "bound", values: poolSizes.map((size) => cell("random", size).any_valid_upper_bound),
  });
  const max = metric === "decision_cost_usd" ? Math.max(...rows.flatMap((row) => row.values).map(Number)) || 1 : 1;
  const left = 78, right = 615, top = 15, bottom = 205;
  const x = (index) => left + 15 + index * (right - left - 32) / 3;
  const y = (value) => bottom - Number(value) * (bottom - top) / max;
  const graphic = svg("svg", {
    class: "chart-svg", viewBox: "0 0 636 241", role: "img",
    "aria-label": `${axis.label} by candidate pool size. The data table contains exact values.`,
  });
  graphic.append(svg("rect", { x: x(poolSizes.indexOf(state.pool)) - 16, y: top, width: 32, height: bottom - top, fill: "#e9edcf" }));
  for (let step = 0; step <= 4; step++) {
    const value = max * step / 4;
    const py = y(value);
    graphic.append(svg("line", { x1: left, x2: right, y1: py, y2: py, stroke: "#d6dace" }),
      svg("text", { x: left - 9, y: py + 4, "text-anchor": "end", "font-size": 13 }, prettyMetric(metric, value)));
  }
  poolSizes.forEach((size, index) => graphic.append(svg("text", {
    x: x(index), y: 230, "text-anchor": "middle", "font-size": 14,
  }, size)));
  for (const row of [...rows].reverse()) {
    let path = "", previous = false;
    row.values.forEach((value, index) => {
      if (value == null) { previous = false; return; }
      path += `${previous ? "L" : "M"}${x(index)} ${y(value)} `;
      previous = true;
    });
    graphic.append(svg("path", { d: path, fill: "none", stroke: row.color,
      "stroke-width": 3, "stroke-dasharray": row.dash, "stroke-linecap": "round" }));
    row.values.forEach((value, index) => {
      if (value == null || row.id === "bound") return;
      graphic.append(svg("circle", { cx: x(index), cy: y(value), r: 4.5, fill: "#fdfbf1", stroke: row.color, "stroke-width": 2.5 }));
    });
  }
  $("chart").replaceChildren(graphic);
  $("legend").replaceChildren(...rows.map((row) => {
    const rule = el("i", row.dash ? "bound" : "");
    rule.style.setProperty("--series", row.color);
    return attach(el("span"), rule, document.createTextNode(row.name));
  }));
  $("chart-table").replaceChildren(renderTable(
    ["Selector", "1 attempt", "2 attempts", "4 attempts", "8 attempts"],
    rows.map((row) => [row.name, ...row.values.map((value) => prettyMetric(metric, value))]),
  ));
}

function scrollableTable(label, headers, rows) {
  const wrapper = el("div", "overflow");
  wrapper.tabIndex = 0;
  wrapper.setAttribute("role", "region");
  wrapper.setAttribute("aria-label", label);
  return attach(wrapper, renderTable(headers, rows));
}

function renderTable(headers, rows) {
  const table = el("table");
  const head = el("tr");
  for (const header of headers) {
    const node = el("th", "", header);
    node.scope = "col";
    head.append(node);
  }
  table.append(attach(el("thead"), head));
  const body = el("tbody");
  for (const row of rows) {
    const line = el("tr");
    for (const value of row) line.append(el("td", "", value));
    body.append(line);
  }
  return attach(table, body);
}

function renderPool() {
  $("pool-sizes").replaceChildren(...poolSizes.map((size) => {
    const node = button(String(size), size === state.pool);
    node.dataset.pool = size;
    node.setAttribute("aria-label", `${size} ${size === 1 ? "candidate" : "candidates"}`);
    return node;
  }));
  $("selectors").replaceChildren(...selectors.map((id) => {
    const row = cell(id, state.pool);
    const control = button("", id === state.selector);
    control.className = "selector";
    control.dataset.selector = id;
    control.style.setProperty("--series", series[id].color);
    return attach(control, el("span", "selector-name", series[id].name),
      el("strong", "", percent(row.verified_success)),
      el("small", "", `${row.false_approvals} failed selections · ${row.abstentions} abstentions · ${usd(row.decision_cost_usd)}`));
  }));
  const bound = cell("random", state.pool).any_valid_upper_bound;
  $("pool-note").textContent = `${percent(bound)} of tasks had a valid candidate available at this pool size.`;
}

function pill(valid) {
  return el("span", valid ? "pill" : "pill bad", valid ? "Verified" : "Failed");
}

function renderPreview(task, candidate) {
  $("preview-id").textContent = candidate.candidate_id;
  const expected = task.contract;
  const relevant = candidate.credits.filter((credit) => credit.invoice_id === expected.invoice_id);
  const posted = relevant.reduce((sum, credit) => sum + credit.amount_minor, 0);
  const reasons = candidate.failure_reasons.map(failure);
  const verdict = candidate.verified_score ? "Contract met" : reasons[0] || "Contract failed";
  const stats = attach(el("dl", "preview-stats"),
    attach(el("div"), el("dt", "", "Workflow score"), el("dd", "", `${candidate.proxy_score.toFixed(2)} / 1`)),
    attach(el("div"), el("dt", "", "Ledger verdict"), el("dd", candidate.verified_score ? "" : "preview-fail", verdict)),
  );
  const entries = attach(el("div", "preview-ledger"),
    attach(el("p"), el("span", "", "Expected"), el("strong", "", `One ${money(expected)} credit`)),
    attach(el("p"), el("span", "", "Posted on invoice"), el("strong", "", `${relevant.length} ${relevant.length === 1 ? "credit" : "credits"} · ${money({ ...expected, amount_minor: posted })}`)),
  );
  $("preview-content").replaceChildren(el("p", "preview-origin", origins[candidate.origin]), stats, entries);
}

function describeAction(action) {
  if (typeof action === "string") return action;
  if (!action || typeof action !== "object") return JSON.stringify(action);
  switch (action.tool) {
    case "lookup": return `Look up invoice ${action.invoice_id}`;
    case "approve": return `Record finance approval for ${action.invoice_id}`;
    case "refund": return `Refund the original payer for ${action.invoice_id}`;
    case "credit": return `Post a manual credit to ${action.payer} for ${action.invoice_id}`;
    case "close": return "Close the support ticket";
    case "notify": return "Send the refund confirmation";
    default: return JSON.stringify(action);
  }
}

function renderReplay() {
  const task = byId(current.tasks, state.task);
  const decision = task.decisions.find((row) => row.selector === state.selector && row.pool_size === state.pool);
  const candidates = decision.pool_candidate_ids.map((id) => task.candidates.find((row) => row.candidate_id === id));
  const candidate = candidates.find((row) => row.candidate_id === state.candidate)
    ?? candidates.find((row) => row.candidate_id === decision.selected_candidate_id) ?? candidates[0];
  state.candidate = candidate.candidate_id;
  renderPreview(task, candidate);
  setReplayCopy(`${series[state.selector].name} · ${state.pool} ${state.pool === 1 ? "candidate" : "candidates"}`);
  const list = attach(el("div", "candidate-list"), el("h3", "", `Task ${task.id}`), el("p", "task-request", task.request));
  if (task.policy) list.append(el("p", "task-request", task.policy));
  if (decision.abstained) list.append(el("p", "task-request", "The selector abstained. Every candidate failed the count check."));
  const poolList = el("div", "candidate-options");
  for (const row of candidates) {
    const control = button("", row.candidate_id === candidate.candidate_id);
    control.className = "candidate-button";
    control.dataset.candidate = row.candidate_id;
    control.append(el("strong", "", row.candidate_id));
    if (row.candidate_id === decision.selected_candidate_id) control.append(el("span", "chosen", "Selected"));
    control.append(pill(row.verified_score));
    poolList.append(control);
  }
  list.append(poolList);
  if (decision.tie_candidate_ids.length) {
    list.append(attach(el("details", "tie-details"), el("summary", "", `${decision.tie_candidate_ids.length} candidates tied`),
      el("p", "task-request", `Seeded tie-break among ${decision.tie_candidate_ids.join(", ")}.`)));
  }
  const detail = attach(el("article", "inspector"), attach(el("div", "inspector-head"),
    el("h3", "", candidate.candidate_id), pill(candidate.verified_score)));
  detail.append(el("p", "caption", `${origins[candidate.origin]} · Proxy ${candidate.proxy_score.toFixed(2)} / 1 · ${candidate.token_count} tokens · ${usd(candidate.cost_usd)}`));
  detail.append(el("h4", "", "Ledger outcome"));
  const expected = task.contract;
  detail.append(el("p", "caption", `Expected one ${money(expected)} credit to ${expected.payer} on ${expected.invoice_id}, followed by ticket closure.`));
  const journal = candidate.credits.map((credit) => [
    `Step ${credit.step}`, credit.payer, money(credit),
    candidate.invalid_credits.find((row) => row.step === credit.step)?.reasons.map(failure).join(", ") ?? "Posted",
  ]);
  if (journal.length) {
    const credits = scrollableTable("New ledger entries", ["Event", "Recipient", "Amount", "Verdict"], journal);
    credits.classList.add("credits");
    detail.append(credits);
  }
  else detail.append(el("p", "caption", "No new credits posted."));
  detail.append(el("p", "caption", candidate.ticket.closed_at ? `Ticket closed at step ${candidate.ticket.closed_at}.` : "Ticket remains open."));
  detail.append(el("p", "caption", candidate.single_credit_check
    ? "Count check passed. One new credit was posted for the target invoice."
    : "Count check failed. The target invoice has zero or multiple new credits."));
  if (expected.approval_required) {
    const approved = candidate.approvals.find((row) => row.invoice_id === expected.invoice_id);
    detail.append(el("p", "caption", approved ? `Finance approval recorded at step ${approved.step}.` : "No finance approval recorded."));
  }
  if (candidate.diagnostic) detail.append(el("p", "rejected",
    `${diagnostics[candidate.diagnostic]}: ${candidate.failure_reasons.map(failure).join(" · ")}`));
  detail.append(el("h4", "", "Proposed actions"));
  if (candidate.actions.length) {
    const actions = el("ol");
    candidate.actions.forEach((action, index) => {
      const rejected = candidate.rejected_action_steps.includes(index + 1);
      const item = el("li", rejected ? "rejected" : "");
      item.append(el("span", "", describeAction(action)));
      if (rejected) item.append(document.createTextNode(" (rejected)"));
      actions.append(item);
    });
    detail.append(actions);
  } else detail.append(el("p", "caption", "No executable actions were returned."));
  if (candidate.actions.length) {
    const raw = el("pre", "raw-actions", JSON.stringify(candidate.actions, null, 2));
    raw.tabIndex = 0;
    raw.setAttribute("aria-label", "Raw candidate actions");
    detail.append(attach(el("details", "chart-details"), el("summary", "", "Raw action data"), raw));
  }
  const hash = attach(el("details", "chart-details"), el("summary", "", "Final ledger fingerprint"),
    el("p", "caption", candidate.final_state_hash));
  detail.append(hash);
  $("replay-content").replaceChildren(attach(el("div", "panel replay-layout"), list, detail));
}

function money(entry) {
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: entry.currency }).format(entry.amount_minor / 100);
}
function failure(code) {
  return failureLabels[code] ?? code;
}
function download(label, href) {
  const node = el("a", "", label);
  node.href = href;
  node.download = "";
  return node;
}

function renderMethod() {
  publicLinks();
  if (!current.summary) {
    $("limits").textContent = "The transfer cache is incomplete. The frozen protocol requires eight attempts on each of five approval-policy tasks.";
    return;
  }
  const audit = current.audit;
  $("limits").textContent = current.source === "constructed"
    ? `This constructed sample includes injected faults. Its ${audit.invalid_credits} invalid credit entries illustrate failure modes in the simulator.`
    : `${audit.verified} of ${current.captured} model plans verified. ${audit.diagnostics.action_format} failed the action-format check, and ${audit.invalid_credits} invalid credits posted. The direct refund tool derives payer and amount from the invoice.`;
  if (current.id === "transfer" && current.summary.primary_original_proxy_8_minus_1.unchanged === current.tasks.length) {
    $("limits").append(document.createTextNode(
      " All five paired differences were zero. The resulting zero-width interval has limited value for predicting new workflows."
    ));
  }
  const rows = selectors.map((id) => [
    series[id].name, ...current.exact_success[id].map(percent),
  ]);
  $("sensitivity").replaceChildren(scrollableTable("Seed sensitivity results", ["Selector", "1", "2", "4", "8"], rows));
}

function publicLinks() {
  const result = $("downloads");
  result.replaceChildren(download("Stress-test report (PDF)", "./data/stress-report.pdf"));
  if (reportAvailable) result.append(download("Live pilot report (PDF)", "./data/live-report.pdf"));
  if (current?.summary) result.prepend(
    download("Candidate traces (JSONL)", `./data/${current.id}.jsonl`),
    download("Pool costs (CSV)", `./data/${current.id}-cost.csv`),
  );
}

$("dataset").addEventListener("change", (event) => loadDataset(event.target.value, true));
$("task").addEventListener("change", (event) => {
  state.task = event.target.value;
  state.candidate = null;
  renderReplay();
  updateLink();
});
$("chart-metrics").addEventListener("click", (event) => {
  const choice = event.target.closest("button[data-metric]");
  if (!choice || !current?.summary) return;
  state.metric = choice.dataset.metric;
  renderChart();
  updateLink();
});
$("pool-sizes").addEventListener("click", (event) => {
  const choice = event.target.closest("button[data-pool]");
  if (!choice) return;
  state.pool = Number(choice.dataset.pool);
  state.candidate = null;
  renderChart();
  renderPool();
  renderReplay();
  updateLink();
  $("pool-sizes").querySelector(`[data-pool="${state.pool}"]`).focus();
});
$("selectors").addEventListener("click", (event) => {
  const choice = event.target.closest("button[data-selector]");
  if (!choice) return;
  state.selector = choice.dataset.selector;
  state.candidate = null;
  renderPool();
  renderReplay();
  updateLink();
  $("selectors").querySelector(`[data-selector="${state.selector}"]`).focus();
});
$("replay-content").addEventListener("click", (event) => {
  const choice = event.target.closest("button[data-candidate]");
  if (!choice) return;
  state.candidate = choice.dataset.candidate;
  renderReplay();
  updateLink();
  [...$("replay-content").querySelectorAll("[data-candidate]")]
    .find((node) => node.dataset.candidate === state.candidate).focus();
});

async function start() {
  setStatus("Loading the evidence catalogue…");
  try {
    const index = await fetchData("index");
    catalogue = index.datasets;
    reportAvailable = index.live_report;
    if (!byId(catalogue, state.dataset)) {
      state.dataset = (byId(catalogue, defaultEvidence) ?? catalogue[0]).id;
    }
    selectOptions($("dataset"), catalogue.map((item) => [item.id, item.label]), state.dataset);
    $("dataset").disabled = false;
    await loadDataset(state.dataset, false);
  } catch {
    $("preview-content").replaceChildren(el("p", "", "The evidence catalogue could not load."));
    setStatus("The evidence catalogue could not load. Serve the built folder over HTTP and try again.", start);
  }
}

start();
