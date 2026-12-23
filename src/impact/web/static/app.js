"use strict";
/* The page. All text is set with textContent, so record names can never become markup. */

const $ = id => document.getElementById(id);
const BRACKET = "engineering:BRACKET-001";
let overview = null, chosen = BRACKET, graph = null, opened = new Set();

/* --- Small helpers --- */
function make(name, options = {}, ...children) {
  const item = document.createElement(name);
  for (const [key, value] of Object.entries(options)) {
    if (key === "text") item.textContent = value;
    else if (key === "class") item.className = value;
    else if (key.startsWith("on")) item.addEventListener(key.slice(2), value);
    else item.setAttribute(key, value);
  }
  item.append(...children.filter(child => child !== null));
  return item;
}

function statusLook(status, unaffected = false) {
  if (status === "OUTDATED") return { style: "o", mark: "\u2715", word: "Outdated" };
  if (status === "NEEDS REVIEW") return { style: "r", mark: "?", word: "Needs review" };
  if (status === "STILL VALID") return { style: "v", mark: "\u2713", word: unaffected ? "Still valid, unaffected" : "Still valid" };
  return { style: "n", mark: "-", word: "Not in view" };
}

function badge(status, unaffected) {
  const look = statusLook(status, unaffected);
  return make("span", { class: `status ${look.style}`, text: `${look.mark} ${look.word}` });
}

function table(heads, rows) {
  const line = (cells, name) => make("tr", {}, ...cells.map((cell, place) => {
    const item = make(name, heads[place].number ? { class: "number" } : {});
    item.append(cell === null || cell === undefined ? "" : cell);
    return item;
  }));
  return make("div", { class: "wide" }, make("table", {},
    make("thead", {}, line(heads.map(head => head.text ?? head), "th")),
    make("tbody", {}, ...rows.map(row => line(row, "td")))));
}

function viewQuery(extra = {}) {
  const query = new URLSearchParams(extra);
  if ($("viewer").value) query.set("viewer", $("viewer").value);
  return query.toString();
}

async function ask(path, body) {
  const options = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  let answer;
  try {
    answer = await fetch(path, options);
  } catch {
    throw new Error("The local server does not answer. Start it again with: impact serve");
  }
  const data = await answer.json();
  if (!answer.ok) throw new Error(data.error);
  return data;
}

/* Runs one action, and shows its problem in the message bar. */
function guarded(work) {
  return async (...words) => {
    $("message").textContent = "";
    try { await work(...words); } catch (problem) { $("message").textContent = problem.message; }
  };
}

/* --- Impact view --- */
async function refresh() {
  overview = await ask(`/api/overview?${viewQuery()}`);
  const next = overview.next;
  $("next-title").textContent = next ? `${next.known}: ${next.title}` : "Every demo change is applied";
  const narrow = Boolean($("viewer").value);
  $("preview").disabled = $("apply").disabled = $("compare").disabled = !next || narrow;
  if (narrow) $("next-title").textContent = 'Choose access "Everything I hold" to make changes';
  $("reset").hidden = overview.saved_in_folder;
  if (!$("strategy").options.length) {
    for (const [key, name] of Object.entries(overview.strategies)) $("strategy").append(new Option(`${key}  ${name}`, key));
    $("strategy").value = "E";
    if (overview.access.length > 1) {
      $("viewer").append(new Option("Everything I hold", ""), ...overview.access.map(label => new Option(`Only ${label}`, label)));
      $("viewer-box").hidden = false;
    }
  }
  for (const kind of ["csv", "json", "html"]) $(`export-${kind}`).href = `/api/export.${kind}?${viewQuery()}`;
  if (!overview.records.some(row => row.record === chosen)) chosen = overview.records[0]?.record;
  drawList();
  await Promise.all([drawAssemblies(), openRecord(chosen, true)]);
}

function drawList() {
  const status = $("filter-status").value, source = $("filter-source").value;
  const text = $("filter-text").value.trim().toLowerCase();
  const rows = overview.records.filter(row => (!status || row.status === status) && (!source || row.source === source)
    && (!text || `${row.record} ${row.title}`.toLowerCase().includes(text)));
  $("list-title").textContent = `Records (${rows.length} of ${overview.records.length})`;
  $("records").replaceChildren(...rows.map(row => make("li", {}, make("button",
    { "aria-current": row.record === chosen, onclick: guarded(() => openRecord(row.record, true)) },
    make("span", { class: "name", text: row.record }), make("span", { class: "about", text: row.title }),
    badge(row.status, row.unaffected)))));
  if (!rows.length) $("records").append(make("li", { class: "empty", text: "No record fits these filters." }));
}

async function drawAssemblies() {
  const get = name => ask(`/api/explain?${viewQuery({ record: name })}`).catch(() => null);
  const [bracket, first, second] = await Promise.all([BRACKET, "engineering:ASSEMBLY-A", "engineering:ASSEMBLY-B"].map(get));
  const boxes = [];
  if (bracket) {
    const [old, fresh] = bracket.revisions;
    const names = Object.keys(old.properties).filter(name => old.properties[name] !== fresh?.properties[name]);
    boxes.push(make("div", {}, make("h3", { text: "Bracket revisions" }),
      table(["Property", `${old.revision} (${old.state.toLowerCase()})`, `${fresh.revision} (${fresh.state.toLowerCase()})`],
        names.map(name => [name, String(old.properties[name]), String(fresh.properties[name])]))));
  }
  for (const [item, rule] of [[first, "Assembly A follows the latest approved bracket"], [second, "Assembly B stays on bracket A"]]) {
    if (item) boxes.push(make("div", {}, make("h3", { text: rule }), make("p", { class: "big" }, badge(item.status, item.unaffected)),
      make("p", { text: item.summary })));
  }
  $("assemblies").replaceChildren(...boxes);
}

async function openRecord(name, startAgain) {
  if (!name) { graph.clear(); graph.draw(null); $("detail").replaceChildren(make("p", { class: "empty", text: "No records to show." })); return; }
  chosen = name;
  if (startAgain) { graph.clear(); opened = new Set(); }
  if (!graph.nodes.has(name) || startAgain) {
    graph.add(await ask(`/api/graph?${viewQuery({ record: name, depth: 4 })}`));
    opened.add(name);
  }
  graph.draw(name);
  if (startAgain) graph.fit(); else graph.show(name);
  drawList();
  drawDetail(await ask(`/api/explain?${viewQuery({ record: name })}`));
}

function drawPath(path) {
  return make("ol", { class: "path" }, ...path.map(step => make("li", {}, step.record,
    step.rule ? make("span", { text: `  ${step.rule.replaceAll("_", " ").toLowerCase()}` }) : null)));
}

function drawDetail(item) {
  const parts = [make("h3", { text: item.record }), make("p", { class: "about", text: item.title }),
    make("p", {}, badge(item.status, item.unaffected), ` revision ${item.revision ?? "none"}`),
    make("p", { text: item.summary }), make("p", {}, make("strong", { text: "Next action: " }), item.next_action)];
  if (item.paths.length) {
    parts.push(make("h3", { text: "Evidence path" }), drawPath(item.paths[0]));
    if (item.paths.length > 1) {
      parts.push(make("details", {}, make("summary", { text: `${item.paths.length - 1} other path(s)` }), ...item.paths.slice(1).map(drawPath)));
    }
  }
  if (item.reasons.length) {
    parts.push(make("h3", { text: "Reasons" }), ...item.reasons.map(reason => make("details", {},
      make("summary", {}, badge(reason.status), ` ${reason.text}`),
      table(["Detail", "Value"], [["Rule", reason.rule], ["Upstream", reason.upstream || "not shown"],
        ["Upstream revision", reason.upstream_revision], ["Property", reason.field === "*" ? "unknown" : reason.field],
        ["Before", reason.before], ["After", reason.after], ["Next action", reason.next_action]]))));
  }
  if (item.gaps.length) parts.push(make("p", {}, make("strong", { text: "Missing evidence: " }), item.gaps.join(" ")));
  $("detail").replaceChildren(...parts);
}

async function runChange(path) {
  const answer = await ask(path, { strategy: $("strategy").value });
  const moved = answer.changes.filter(row => row.status_changed);
  const trace = answer.trace;
  $("outcome").hidden = false;
  $("outcome").replaceChildren(
    make("p", {}, make("strong", { text: answer.committed ? "Applied: " : "Preview only, nothing saved: " }),
      `${answer.title}. `,
      `${moved.length} of ${answer.changes.length + answer.unchanged_records} records change status.`),
    moved.length ? table(["Record", "Before", "After", "Why"], moved.map(row => [row.record, badge(row.before), badge(row.after), row.why]))
      : make("p", { text: "No record changes status." }),
    make("details", {}, make("summary", { text: `How strategy ${answer.strategy} computed this` }),
      make("p", { text: `Steps: ${trace.path.join(", then ")}. Records evaluated: ${trace.nodes}. Time on this computer: ${answer.total_ms} ms.` }),
      trace.batches.length ? table(["Batch", "Done", "Waiting", "Finish, ms", "Restart, ms", "Decision"].map((text, i) => ({ text, number: i < 5 })),
        trace.batches.map(row => [row.batch, row.done, row.frontier, (row.remaining_ns / 1e6).toFixed(3), (row.restart_ns / 1e6).toFixed(3), row.decision]))
        : null));
  if (answer.committed) await refresh();
}

/* --- History view --- */
async function drawHistory() {
  const box = $("history-record"), kept = box.value || chosen;
  box.replaceChildren(...overview.records.map(row => new Option(row.record)));
  box.value = kept;
  if (!$("as-of").value) $("as-of").value = $("known").value = overview.clock;
  await Promise.all([drawTimeline(), drawPast()]);
}

async function drawTimeline() {
  const rows = await ask(`/api/history?${viewQuery({ record: $("history-record").value })}`);
  $("timeline").replaceChildren(table(["Known on", "Revision", "Status", "Why"],
    rows.map(row => [row.known, row.revision ?? "none", badge(row.status), row.why])));
}

async function drawPast() {
  const past = await ask(`/api/overview?${viewQuery({ as_of: $("as-of").value, known: $("known").value })}`);
  const today = new Map(overview.records.map(row => [row.record, row.status]));
  $("past").replaceChildren(past.records.length
    ? table(["Record", "Revision", "Status then", "Status now"], past.records.map(row =>
      [row.record, row.revision ?? "none", badge(row.status, row.unaffected), badge(today.get(row.record))]))
    : make("p", { class: "empty", text: "Nothing was known yet on that date." }));
}

/* --- Identity view --- */
async function drawIdentity() {
  const answer = await ask(`/api/matches?${viewQuery()}`);
  const narrow = Boolean($("viewer").value);
  const open = answer.questions.filter(item => item.state !== "CONFIRMED"), done = answer.questions.filter(item => item.state === "CONFIRMED");
  $("questions").replaceChildren(
    ...(open.length ? open.map(item => questionCard(item, narrow)) : [make("p", { class: "empty", text: "No open identity questions." })]),
    make("h3", { text: "Confirmed" }),
    table(["Reference", "Record", "Reason"], done.map(item => [item.ref, item.record, item.note])));
  $("identity-history").replaceChildren(table(["In force from", "Reference", "Decision", "Record", "Reason"],
    answer.history.map(row => [row.effective, row.ref, row.state.toLowerCase(), row.record, row.note])));
}

function questionCard(item, narrow) {
  if (item.state === "RESTRICTED" || narrow) {
    return make("div", { class: "card" }, make("h3", { text: item.ref }),
      make("p", { text: `${item.state.toLowerCase()}. Used by ${item.used_by.join(", ") || "nothing"}. This access cannot decide it.` }));
  }
  const id = `pick-${item.ref.replace(/[^a-z0-9]/gi, "")}`;
  const pick = make("select", { id }), note = make("input", { id: `${id}-note`, size: 34, required: "" });
  const hints = item.suggestions.map(s => s.record);
  for (const s of item.suggestions) pick.append(new Option(`${s.record} (${s.type.replace("_", " ")}, similar name ${s.name_similarity})`, s.record));
  for (const row of overview.records) if (!hints.includes(row.record)) pick.append(new Option(row.record));
  const decide = state => guarded(async () => {
    const answer = await ask("/api/review", { ref: item.ref, state, record: state === "CONFIRMED" ? pick.value : null, note: note.value, strategy: $("strategy").value });
    await refresh();
    await drawIdentity();
    const moved = answer.changes.filter(row => row.status_changed);
    $("questions").prepend(make("p", { class: "card", role: "status",
      text: `Saved. ${moved.length ? moved.map(row => `${row.record}: ${row.before.toLowerCase()} to ${row.after.toLowerCase()}`).join("; ") : "No status changed."}` }));
  });
  return make("div", { class: "card" }, make("h3", { text: item.ref }),
    make("p", { text: `${item.state.toLowerCase()}. ${item.note}. Used by ${item.used_by.join(", ") || "nothing"}.` }),
    make("form", { onsubmit: event => event.preventDefault() },
      make("label", { for: id }, "Record ", pick), make("label", { for: `${id}-note` }, "Reason ", note),
      make("button", { type: "button", class: "main", onclick: decide("CONFIRMED"), text: "Same record" }),
      make("button", { type: "button", onclick: decide("REJECTED"), text: "Not the same" })));
}

/* --- Strategies view --- */
async function drawStrategies() {
  const saved = await ask("/api/measured");
  $("measured").replaceChildren(...(saved.benchmark ? drawBenchmark(saved.benchmark)
    : [make("p", { class: "empty", text: "No measured results are bundled with this copy." })]));
  $("trace").replaceChildren(...(saved.trace ? drawTrace(saved.trace)
    : [make("p", { class: "empty", text: "No measured trace is bundled with this copy." })]));
}

async function compareAll() {
  const answer = await ask("/api/compare");
  $("compared").replaceChildren(make("p", { text: answer.title }),
    table(["Strategy", "Steps taken", { text: "Records evaluated", number: true }, { text: "Time here, ms", number: true }, "Same answer as A"],
      answer.rows.map(row => [`${row.strategy}  ${row.name}`, row.path.join(", then "), row.records_evaluated, row.total_ms.toFixed(3),
        row.same_answer_as_full ? "\u2713 Yes" : "\u2715 No"])));
}

/* --- Tabs --- */
const TABS = ["impact", "history", "identity", "strategies"];
const DRAW = { history: drawHistory, identity: drawIdentity, strategies: drawStrategies };

const openTab = guarded(async name => {
  for (const other of TABS) {
    const same = other === name;
    $(`tab-${other}`).setAttribute("aria-selected", same);
    $(`tab-${other}`).tabIndex = same ? 0 : -1;
    $(`panel-${other}`).hidden = !same;
  }
  if (DRAW[name]) await DRAW[name]();
});

function connect() {
  TABS.forEach((name, place) => {
    $(`tab-${name}`).addEventListener("click", () => openTab(name));
    $(`tab-${name}`).addEventListener("keydown", event => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      const next = TABS[(place + step + TABS.length) % TABS.length];
      $(`tab-${next}`).focus();
      openTab(next);
    });
  });
  $("preview").addEventListener("click", guarded(() => runChange("/api/preview")));
  $("apply").addEventListener("click", guarded(() => runChange("/api/apply")));
  $("reset").addEventListener("click", guarded(async () => { await ask("/api/reset", {}); $("outcome").hidden = true; await refresh(); }));
  for (const id of ["filter-status", "filter-source", "filter-text"]) $(id).addEventListener("input", drawList);
  $("viewer").addEventListener("change", guarded(refresh));
  $("zoom-in").addEventListener("click", () => graph.zoom(1.25));
  $("zoom-out").addEventListener("click", () => graph.zoom(0.8));
  $("fit").addEventListener("click", () => graph.fit());
  $("expand").addEventListener("click", guarded(async () => {
    graph.add(await ask(`/api/graph?${viewQuery({ record: chosen, depth: 1 })}`));
    const edges = [...graph.nodes.keys()].filter(name => !opened.has(name)).slice(0, 12);
    for (const name of edges) { graph.add(await ask(`/api/graph?${viewQuery({ record: name, depth: 1 })}`)); opened.add(name); }
    graph.draw(chosen);
    graph.fit();
  }));
  $("show-past").addEventListener("click", guarded(drawPast));
  $("history-record").addEventListener("change", guarded(drawTimeline));
  $("compare").addEventListener("click", guarded(compareAll));
}

graph = new Graph($("graph"), guarded(name => openRecord(name, false)));
connect();
guarded(refresh)();
