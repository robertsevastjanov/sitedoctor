"use strict";
/* The working screens of SiteDoctor: check, problems, paths, compare, report (the whole site: site.js).
   No framework and no build step. Whatever a site sends (titles, link texts, headers) goes through h() into text
   nodes, never into markup. The texts and proposals come from the Python side (sitedoctor/advice.py). */

const $ = (sel) => document.querySelector(sel);

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(9).filter((x) => x !== null && x !== undefined && x !== false && x !== ""));
  return el;
}

function svg(tag, attrs, ...kids) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}

const ICONS = {
  fork: "M2 12h6M8 12c5 0 4-6 9-6h4M8 12c5 0 4 6 9 6h4M18 2.500l3.500 3.500L18 9.500M18 14.500l3.500 3.500-3.500 3.500",
  check: "M5 12.500l4.500 4.500L19 7.500", cross: "M6.500 6.500l11 11M17.500 6.500l-11 11", play: "M7 4.500v15l12.500-7.500z",
  back: "M20 12H4M10 6l-6 6 6 6", left: "M14.500 6l-6 6 6 6", right: "M9.500 6l6 6-6 6", up: "M7 17L17 7M9 7h8v8",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1", out: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6", page: "M3 5h18v14H3zM3 9.500h18",
  down: "M12 4v11M6.500 10l5.500 5.500 5.500-5.500M4 20h16", print: "M7 8V3h10v5M7 17H4V8h16v9h-3M7 14h10v7H7z",
  list: "M4 6h16M4 12h16M4 18h16", stop: "M7 7h10v10H7z", bang: "M12 5v9M12 17.500v1.500", dash: "M7 12h10",
  open: "M4 19V5h6l2 3h8v11z", again: "M19.500 12a7.500 7.500 0 1 1-2.400-5.500M19.500 3v5h-5",
};
const icon = (name, size = 18) => svg("svg", { viewBox: "0 0 24 24", width: size, height: size, class: "icon", "aria-hidden": "true" },
  svg("path", { d: ICONS[name] }));

/** A value inside the quotes of an attribute that a person copies into a page. */
const attr = (text) => String(text).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const pad = (n) => String(n).padStart(2, "0");

/* ---- state ---------------------------------------------------------------------------------------------------- */

const S = {
  view: "check", key: "",
  address: "",       // what is typed on the first screen
  run: null,         // the check in progress, or one that ended without a result
  now: null,         // answer of /api/report for the latest result
  earlier: null,     // the report it is compared with
  source: null,      // {kind: "site" | "sample" | "file", version}
  filter: { status: "all", stage: "", text: "" },
  mode: "map", item: 0, server: "nginx", typed: {}, tests: {}, testing: "",
  group: "all", format: "md",
  site: null, siteSource: null, // answer of /api/site-report, and where it came from
  group2: "", at: "", filter2: "", scope: "page", // on the site screen: the problem, the address; for the report: page or site
};

const busy = () => Boolean(S.run && !S.run.done);
const rows = () => (S.now ? S.now.rows : []);
const isSample = () => Boolean(S.now ? S.now.report.note.startsWith("Sample data") : S.site?.note);
const rowAt = () => rows().find((r) => r.key === S.key) || rows()[0];

function keep() { // for a reload of this tab only; the browser drops it when the tab is closed
  try { sessionStorage.setItem("sitedoctor", JSON.stringify({ now: S.now, earlier: S.earlier, source: S.source, site: S.site, siteSource: S.siteSource, group2: S.group2, scope: S.scope })); } catch { /* full or off */ }
}

function restore() {
  try { Object.assign(S, JSON.parse(sessionStorage.getItem("sitedoctor")) || {}); } catch { /* nothing kept */ }
}

/* ---- the local server ------------------------------------------------------------------------------------------ */

async function call(path, options = {}) {
  let res;
  try {
    res = await fetch(path, { ...options, headers: { "X-SiteDoctor": "1" } });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new Error("SiteDoctor itself does not answer. Start it again in the terminal: python3 -m sitedoctor serve");
  }
  if (res.status === 429) throw new Error("Two checks are already running. Wait until one ends, or cancel it.");
  if (!res.ok) {
    const text = await res.text();
    let message = text;
    try { message = JSON.parse(text).error; } catch { /* plain text */ }
    throw new Error(message);
  }
  return res;
}

async function* lines(res) {
  const reader = res.body.getReader(), decoder = new TextDecoder();
  for (let rest = ""; ;) {
    const { done, value } = await reader.read();
    rest += decoder.decode(value, { stream: !done });
    const parts = rest.split("\n");
    rest = parts.pop();
    for (const p of parts) if (p.trim()) yield JSON.parse(p);
    if (done) return;
  }
}

const sameAddress = (a, b) => {
  const plain = (x) => (x.includes("://") ? x : "https://" + x).replace(/\/+$/, "").toLowerCase();
  return plain(a) === plain(b);
};

/** A finished report becomes the current result. */
async function take(report, earlier, source) {
  const res = await call("/api/report", { method: "POST", body: JSON.stringify({ report, earlier, sample: source.kind === "sample" }) });
  S.now = await res.json();
  Object.assign(S, { earlier, source, tests: {}, typed: {}, item: 0, group: "all", filter: { status: "all", stage: "", text: "" }, scope: "page" });
  S.key = S.now.rows.length ? S.now.rows[0].key : "";
  keep();
}

async function check(source, address) {
  if (busy()) return;
  const run = { source, target: address, findings: [], done: false, error: "", began: performance.now(), abort: new AbortController() };
  S.run = run;
  S.address = source.kind === "site" ? address : S.address;
  render();
  $("#main")?.focus();
  try {
    const path = source.kind === "sample" ? `/api/sample?version=${source.version}&path=${encodeURIComponent(source.path || "/")}` : `/api/diagnose?url=${encodeURIComponent(address)}`;
    const res = await call(path, { signal: run.abort.signal });
    run.target = res.headers.get("X-SiteDoctor-Target") || address;
    for await (const f of lines(res)) {
      if (f.check === "input" || f.check === "internal") throw new Error(f.summary);
      run.findings.push(f);
      progress();
    }
    const same = S.now && (source.kind === "sample" ? isSample() && source.version === "after" && (S.source.path || "/") === (source.path || "/") : sameAddress(S.now.report.target, run.target));
    const before = same ? S.now.report : null; // the second run of the same page is compared with the first
    await take({ target: run.target, findings: run.findings }, before, source);
    run.took = performance.now() - run.began;
    S.now.took = run.took;
    keep();
    say(verdict().join(". "));
  } catch (e) {
    run.error = e.name === "AbortError" ? "Cancelled. No further request is made." : sentence(e.message);
    run.cancelled = e.name === "AbortError";
    say(run.error);
  }
  run.done = true;
  if (!run.error) S.run = null;
  render();
  $(run.error ? "#address" : "#main")?.focus();
}

const sentence = (t) => t.charAt(0).toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? "" : ".");

function openFile(done) {
  const input = h("input", { type: "file", accept: ".json,application/json", onchange: async () => {
    try {
      let data;
      try { data = JSON.parse(await input.files[0].text()); } catch { throw new Error("This file is not a SiteDoctor JSON report."); }
      await done(data);
    } catch (e) {
      S.run = { done: true, error: sentence(e.message), findings: [], target: "", file: true };
      say(S.run.error);
    }
    render();
  } });
  input.click();
}

const openReport = () => openFile(async (data) => {
  const sample = String(data?.note || "").startsWith("Sample data");
  if (data?.format) { // a whole site
    await takeSite(data, null, sample ? { kind: "sample", version: "before" } : { kind: "file" });
    S.run = null;
    location.hash = "#site";
    return;
  }
  await take(data, null, sample ? { kind: "sample", version: "before" } : { kind: "file" });
  S.run = null;
  S.address = sample ? "" : S.now.report.target;
  location.hash = "#problems";
});

const openEarlier = () => openFile(async (data) => {
  const source = S.source;
  await take(S.now.report, data, source);
  S.run = null;
});

/* ---- the seven stages ------------------------------------------------------------------------------------------ */

const STAGES = [
  { name: "Name", ask: "Which server has this name?", checks: ["dns"] },
  { name: "Connection", ask: "Does it accept a connection?", checks: ["target", "tcp"] },
  { name: "Certificate", ask: "Is the traffic encrypted and trusted?", checks: ["tls"] },
  { name: "Server", ask: "Does the page come back?", checks: ["http"] },
  { name: "Protection", ask: "Which safety rules does it send?", checks: ["hsts", "csp", "nosniff", "framing", "referrer", "disclosure"] },
  { name: "Page", ask: "Can people and search engines read it? Do its links work?", checks: ["seo", "access", "forms", "weight", "links"] },
  { name: "Speed", ask: "How long does one answer take?", checks: ["latency"] },
];
const STOPS = 4; // a failure in one of the first four stages ends the way
const LEVEL = { ok: 0, info: 0, warn: 1, fail: 2 };

function outcome(stage, mine) {
  const d = Object.fromEntries(mine.map((f) => [f.check, f.data || {}]));
  const bad = mine.flatMap((f) => (f.data.issues ? f.data.issues : [f])).filter((x) => LEVEL[x.status]);
  const fails = bad.filter((x) => x.status === "fail").length;
  const count = [fails && plural(fails, "failure"), bad.length - fails && plural(bad.length - fails, "warning")].filter(Boolean).join(", ");
  switch (stage.name) {
    case "Name": {
      const all = [...(d.dns.ipv4 || []), ...(d.dns.ipv6 || [])];
      return all.length ? all.slice(0, 2).join(", ") + (all.length > 2 ? ` and ${all.length - 2} more` : "") : "No server has this name";
    }
    case "Connection":
      return d.target ? "Refused: private address" : d.tcp.error === "TimeoutError" ? "No answer in time" : d.tcp.error ? "Refused by the server" : `Open, ${d.tcp.ms} ms`;
    case "Certificate": return d.tls.days_left >= 0 ? `${d.tls.version}, ${plural(d.tls.days_left, "day")} left` : mine[0].summary;
    case "Server": {
      const hops = (d.http.chain || []).length - 1;
      return d.http.status ? `${d.http.status}${hops > 0 ? `, ${plural(hops, "redirect")}` : ""}` : d.http.error === "TimeoutError" ? "No answer in time" : "No usable answer";
    }
    case "Speed": return d.latency.median_ms === undefined ? "No answer" : `${d.latency.median_ms} ms, median of ${d.latency.ok_runs}`;
    default: return count || (stage.name === "Page" ? "Nothing found in the page" : "All rules are sent");
  }
}

/** What is known about each stage: idle, run, ok, warn, fail, cut (the way ends here), skip or none. */
function stages(findings, done) {
  const at = (f) => STAGES.findIndex((s) => s.checks.includes(f.check));
  let cut = "", running = false;
  return STAGES.map((stage, i) => {
    const mine = findings.filter((f) => at(f) === i);
    const later = findings.some((f) => at(f) > i);
    const complete = done || later || mine.some((f) => f.check === stage.checks.at(-1)) || mine.some((f) => f.check === "target");
    const bad = mine.flatMap((f) => (f.data.issues ? f.data.issues : [f])).filter((x) => LEVEL[x.status]);
    const base = { ...stage, problems: bad.length, text: "" };
    if (cut) return { ...base, problems: 0, state: "skip", text: `Not reached: the way ends at ${cut}` };
    if (!mine.length && complete) return { ...base, state: "none", text: i === 2 ? "Not used over plain HTTP" : "Nothing to check" };
    if (!complete) {
      const state = running ? "idle" : findings.length || S.run ? "run" : "idle";
      running = true;
      return { ...base, state, text: mine.length && state === "run" ? "Requesting the links…" : "" };
    }
    const worst = Math.max(0, ...bad.map((x) => LEVEL[x.status]));
    if (worst === 2 && i < STOPS) { cut = stage.name; return { ...base, state: "cut", text: outcome(stage, mine) }; }
    return { ...base, state: ["ok", "warn", "fail"][worst], text: outcome(stage, mine) };
  });
}

const NODE = { ok: "check", warn: "bang", fail: "bang", cut: "cross", none: "dash" };

function route(list, open) {
  const way = h("ol", { class: "route", "aria-label": "The way to the page" }, list.map((s, i) => {
    const names = open && s.problems ? rows().filter((r) => r.stage === s.name) : [];
    return h("li", { "data-state": s.state, "data-next": list[i + 1]?.state },
      h("div", { class: "sign" }, h("b", {}, s.name), h("span", {}, s.text || s.ask)),
      h("span", { class: "node" }, NODE[s.state] && icon(NODE[s.state], 20)),
      names.length ? h("a", { class: s.state === "cut" ? "branch word" : "branch", href: "#problems", onclick: () => { S.filter = { status: "all", stage: s.name, text: "" }; S.key = names[0].key; } },
        h("span", { class: "curve" }), h("strong", { class: "big" }, s.state === "cut" ? names[0].now.word : String(names.length)),
        h("span", { class: "sr" }, `${names.length === 1 ? "problem" : "problems"}: `),
        h("span", { class: "names" }, names.slice(0, 8).map((r) => h("span", { "data-status": r.status }, r.title)),
          names.length > 8 && h("span", { class: "rest" }, `and ${names.length - 8} more`))) : null);
  }));
  if (open) way.style.gridTemplateColumns = list.map((s) => (s.problems && s.state !== "skip" ? "minmax(0, 2fr)" : "minmax(0, 1fr)")).join(" "); // room where the problems are
  return way;
}

function verdict() {
  const { fail, warn } = S.now.counts, cut = rows().find((r) => r.root && r.status === "fail");
  if (!fail && !warn) return ["No problems found by these checks"];
  const parts = [fail && plural(fail, "failure"), warn && plural(warn, "warning")].filter(Boolean).join(", ");
  return cut ? [`The way ends at ${cut.stage}`, cut.title] : [plural(fail + warn, "problem"), parts];
}

/* ---- parts shared by the screens -------------------------------------------------------------------------------- */

const segmented = (label, options, value, pick) => h("div", { class: "segmented", role: "group", "aria-label": label },
  options.map(([id, text, n]) => h("button", { type: "button", id: `seg-${id}`, "aria-pressed": String(id === value), onclick: () => { pick(id); render(); } },
    text, n !== undefined && h("i", {}, String(n)))));

const mainButton = (text, sign, act, more = {}) => h("button", { type: "button", class: "main", id: "main", onclick: act, ...more }, icon(sign, 20), text);
const sideButton = (text, sign, act, more = {}) => h("button", { type: "button", class: "side", onclick: act, ...more }, icon(sign, 16), text);
const lead = (sign, title, text) => h("div", { class: `lead ${sign.split(" ")[1] || ""}` }, icon(sign.split(" ")[0], 30), h("p", {}, h("b", {}, title), text && h("span", {}, text)));

function busyBar() {
  if (S.run.site) return [lead("fork", plural(S.run.met.filter((r) => r.kind === "page").length, "page") + " read", "Up to 50"), h("p", { class: "field still" }, S.run.target || "Demo Bakery, the sample"),
    h("button", { type: "button", class: "main quiet", id: "main", onclick: () => S.run.abort.abort() }, icon("stop", 20), "Cancel")];
  const list = stages(S.run.findings, false), at = Math.max(0, list.findIndex((s) => s.state === "run"));
  return [lead("fork", `${list[at].name}`, `Step ${at + 1} of ${list.length}`),
    h("p", { class: "field still" }, S.run.target || S.now?.report.target || "Demo Bakery, the sample"),
    h("button", { type: "button", class: "main quiet", id: "main", onclick: () => S.run.abort.abort() }, icon("stop", 20), "Cancel")];
}

let copied = 0;
async function copy(text, button) {
  let done = true;
  try { await navigator.clipboard.writeText(text); } catch {
    const box = h("textarea", { class: "sr" }, text);
    document.body.append(box);
    box.select();
    done = document.execCommand("copy");
    box.remove();
  }
  const before = [...button.childNodes];
  button.replaceChildren(icon(done ? "check" : "cross", 20), done ? "Copied" : "Copy it by hand");
  say(done ? "Copied" : "The browser did not allow copying");
  clearTimeout(copied);
  copied = setTimeout(() => button.isConnected && button.replaceChildren(...before), 1600);
}

/* ---- 1. check --------------------------------------------------------------------------------------------------- */

const checkView = {
  crumb() {
    if (busy()) return "Check in progress";
    if (S.run?.error) return S.run.cancelled ? "Cancelled" : "Not checked";
    if (!S.now) return "New check";
    const took = S.now.took ? ` in ${(S.now.took / 1000).toFixed(1)} s` : "";
    return `${S.now.page.host}, checked ${S.now.report.checked}${took}`;
  },
  title() {
    if (busy()) return `Checking ${S.run.target ? hostOf(S.run.target) : "the sample"}`;
    if (S.run?.error) return S.run.cancelled ? "Check cancelled" : S.run.file ? "This file cannot be opened" : "This address was not checked";
    return S.now ? verdict()[0] : "Check a page";
  },
  tools: () => !busy() && [S.now && !S.run && !rows().some((r) => r.root && r.status === "fail") && sideButton("The whole site", "list", () => { location.hash = "#site"; }, { class: "side dark", id: "whole" }),
    S.now && sideButton("Try sample", "play", trySample, { class: "side dark", id: "sample" }),
    sideButton("Open a saved report", "open", openReport, { class: "side dark", id: "open" })],
  desk() {
    if (busy()) return route(stages(S.run.findings, false));
    if (S.run?.error) return [h("div", { class: S.run.cancelled ? "notice calm" : "notice", role: "alert" }, icon(S.run.cancelled ? "stop" : "cross", 22), h("p", {}, S.run.error)),
      route(stages(S.run.findings, false).map((s) => (s.state === "run" ? { ...s, state: "idle", text: "" } : s)))];
    if (S.now) return [route(stages(S.now.report.findings, true), true), !rows().length && clean()];
    return [route(stages([], false)), sampleCard()];
  },
  bar() {
    if (busy()) return busyBar();
    const same = () => S.now && !S.run && (S.source.kind === "sample" ? !input.value.trim() : sameAddress(input.value.trim(), S.now.report.target));
    const go = () => { const v = input.value.trim(); return v ? check({ kind: "site" }, v) : input.focus(); };
    const input = h("input", { id: "address", type: "text", inputmode: "url", autocomplete: "off", autocapitalize: "off", spellcheck: "false",
      placeholder: isSample() ? "another address" : "example.com", "aria-label": "Address of the page", value: S.address,
      oninput: () => { S.address = input.value; button.replaceWith(button = next()); },
      onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } } });
    const next = () => (same() ? (rows().length === 1 ? mainButton("Show the repair", "fork", toPath)
      : rows().length ? mainButton(`Review ${plural(rows().length, "problem")}`, "right", () => { location.hash = "#problems"; })
      : mainButton("Open the report", "right", () => { location.hash = "#report"; })) : mainButton("Check", "play", go));
    let button = next();
    return [lead("fork", S.now && !S.run ? verdict()[1] || "Nothing to repair here" : "Address of the page", S.now && !S.run ? "Or check another page" : document.body.dataset.private === "yes" ? "Public and private addresses" : "Public addresses only"),
      h("div", { class: "field" }, input), button];
  },
};

const hostOf = (url) => { try { return new URL(url.includes("://") ? url : "https://" + url).host; } catch { return url; } };

const corners = () => ["a", "b", "c", "d"].map((c) => h("i", { class: "corner " + c }));

const trySample = () => { S.address = ""; check({ kind: "sample", version: "before" }, ""); };

const sampleCard = () => h("section", { class: "try", "aria-labelledby": "try" },
  h("div", { class: "frame" }, corners(), h("div", { class: "sheet small" }, h("p", { class: "tab" }, icon("page", 14), "No title"), h("p", { class: "h1" }, "Demo Bakery"),
    h("p", { class: "links" }, h("span", {}, "Offers"), h("span", {}, "About us"), h("span", { class: "bad" }, "Christmas offer")))),
  h("div", {}, h("h2", { id: "try" }, "No address at hand?"),
    h("p", {}, "Demo Bakery is a fictional shop with planted problems. SiteDoctor runs it on this computer, so it works without internet."),
    h("button", { type: "button", class: "sample", id: "sample", onclick: trySample }, icon("play", 20), "Try sample")));

const clean = () => h("section", { class: "clean" }, h("h2", {}, "What this result does not say"),
  h("ul", {}, S.now.not_checked.map((t) => h("li", {}, t))));

/* ---- 2. problems ------------------------------------------------------------------------------------------------- */

const SEVERITY = { fail: "Failure", warn: "Warning" };
const mark = (status) => h("span", { class: "mark", "data-status": status }, SEVERITY[status]);

function visible() {
  const { status, stage, text } = S.filter, t = text.trim().toLowerCase();
  return rows().filter((r) => (status === "all" || r.status === status) && (!stage || r.stage === stage)
    && (!t || [r.title, r.stage, r.where, r.evidence, r.text].join(" ").toLowerCase().includes(t)));
}

const detail = (r) => [
  h("h2", {}, r.title),
  h("p", { class: "facts" }, mark(r.status), h("span", {}, r.stage), h("span", {}, r.where)),
  r.root && h("p", { class: "relation" }, h("b", {}, "Root cause."), " Repair it first: what follows below depends on it."),
  r.follows && h("p", { class: "relation" }, `${r.follows.how}: `, h("b", {}, r.follows.title)),
  h("h3", {}, "Evidence"), h("pre", { class: "raw" }, r.evidence, r.more ? ` and ${r.more} more` : ""),
  r.why && [h("h3", {}, "Why it matters"), h("p", {}, r.why)],
  r.change && [h("h3", {}, "What to change"), h("p", {}, r.change), r.caution && h("p", { class: "caution" }, h("b", {}, "Careful: "), r.caution)],
];

const narrow = matchMedia("(max-width: 899px)");

function select(key, focus) {
  S.key = key;
  for (const tr of document.querySelectorAll("tr[data-key]")) {
    const on = tr.dataset.key === key;
    tr.setAttribute("aria-selected", String(on));
    tr.tabIndex = on ? 0 : -1;
    if (on && focus) { tr.focus({ preventScroll: true }); tr.scrollIntoView({ block: "nearest" }); }
  }
  showDetail();
  $("#bar").replaceChildren(...[problemsView.bar()].flat());
}

function showDetail() {
  const r = visible().find((x) => x.key === S.key);
  document.querySelector("tr.more")?.remove();
  if (!r) return $("#detail").replaceChildren();
  if (narrow.matches) {
    $("#detail").replaceChildren();
    document.querySelector(`tr[data-key="${CSS.escape(r.key)}"]`).after(h("tr", { class: "more" }, h("td", { colspan: 6 }, detail(r))));
  } else $("#detail").replaceChildren(...detail(r).flat(9).filter(Boolean));
}

const toPath = () => { S.mode = "map"; S.item = 0; location.hash = "#paths/" + S.key; };

const problemsView = {
  crumb: () => `${S.now.page.host}${S.now.page.path}`,
  title: () => (rows().length ? "Problems" : "No problems found"),
  tools() {
    if (!rows().length) return null;
    const { fail, warn } = S.now.counts, names = STAGES.map((s) => s.name).filter((n) => rows().some((r) => r.stage === n));
    const pick = (change) => { Object.assign(S.filter, change); };
    return [
      h("input", { id: "filter", type: "search", placeholder: "Filter", "aria-label": "Filter the problems", value: S.filter.text,
        oninput: (e) => { S.filter.text = e.target.value; list(); } }),
      h("select", { id: "stage", "aria-label": "Stage", onchange: (e) => { pick({ stage: e.target.value }); render(); } },
        h("option", { value: "" }, "All stages"),
        names.map((n) => h("option", { value: n, selected: n === S.filter.stage }, `${n} (${rows().filter((r) => r.stage === n).length})`))),
      segmented("Severity", [["all", "All", fail + warn], ["fail", "Failures", fail], ["warn", "Warnings", warn]], S.filter.status, (status) => pick({ status }))];
  },
  desk() {
    if (!rows().length) return [h("p", { class: "zero" }, h("strong", { class: "big" }, "0"), "problems found by these checks"), clean()];
    return h("div", { class: "review" },
      h("div", { class: "scroll" }, h("table", { class: "problems", role: "grid", "aria-label": "Problems, the cause first" },
        h("thead", {}, h("tr", {}, ["No.", "Severity", "Problem", "Stage", "Where", "Evidence"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", { id: "rows" }))),
      h("aside", { id: "detail", "aria-label": "Selected problem", "aria-live": "polite" }));
  },
  after: () => rows().length && list(),
  bar() {
    if (busy()) return busyBar();
    if (!rows().length) return [lead("check", "Nothing to repair here", "Within the limits of these checks"), h("p", { class: "field still" }, S.now.report.target),
      mainButton("Open the report", "right", () => { location.hash = "#report"; })];
    const list = visible(), r = list.find((x) => x.key === S.key), n = rows().findIndex((x) => x.key === S.key) + 1;
    return [lead("list", r ? `Problem ${n} of ${rows().length}` : "Nothing selected", r ? `${SEVERITY[r.status]}, ${r.stage}` : "Change the filter"),
      h("p", { class: "field still words" }, r ? r.title : "No problem matches the filter"),
      mainButton("Show the repair", "fork", toPath, { disabled: !r })];
  },
};

function list() {
  const shown = visible(), all = rows();
  if (!shown.some((r) => r.key === S.key) && shown.length) S.key = shown[0].key;
  $("#rows").replaceChildren(...(shown.length ? shown.map((r) => h("tr", { "data-key": r.key, "data-status": r.status, class: r.follows ? "follows" : null,
    onclick: () => select(r.key), ondblclick: toPath },
  h("td", { class: "no" }, pad(all.indexOf(r) + 1)), h("td", {}, mark(r.status)),
  h("td", { class: "what" }, h("span", {}, r.title), r.root && h("em", {}, "Root cause"), r.follows && h("small", {}, `${r.follows.how.toLowerCase()} ${pad(all.findIndex((x) => x.key === r.follows.key) + 1)}`)),
  h("td", { class: "stage" }, r.stage), h("td", { class: "where" }, r.where), h("td", { class: "seen" }, r.evidence)))
    : [h("tr", { class: "none" }, h("td", { colspan: 6 }, "No problem matches the filter. ",
      h("button", { type: "button", class: "text", onclick: () => { S.filter = { status: "all", stage: "", text: "" }; render(); } }, "Show all")))]));
  select(S.key);
}

/* ---- 3. paths ----------------------------------------------------------------------------------------------------- */

const current = (r) => (r.links ? r.links[Math.min(S.item, r.links.length - 1)] : null);
const typedPath = (link) => S.typed[link.path] ?? link.proposal?.path ?? "";
const tested = (link) => S.tests[link.path + " " + typedPath(link)];

/** The two ends of the map: what is there now, and what is proposed. Solid = really requested, dashed = a proposal. */
function ends(r) {
  const link = current(r);
  if (!link) {
    const item = r.items[S.item];
    return { now: { ...r.now, code: item && r.items.length > 1 && !item.key ? item.now : r.now.code },
      after: { ...r.after, code: item && !item.key && !r.remove ? item.after : r.after.code, state: "proposed",
        label: r.stage === "Protection" || r.items.length ? "Proposed. A new check confirms it." : "The goal. A new check confirms it." } };
  }
  const path = typedPath(link), t = tested(link);
  const after = S.testing === link.path ? { word: "TESTING", state: "testing", label: "Requesting the address", code: path }
    : !path ? { word: "NO PROPOSAL", state: "empty", label: "No similar link on this page. Type the right address below.", code: "" }
      : !t ? { word: "PROPOSED", state: "proposed", label: link.proposal?.path === path ? `Most similar working link on this page (“${link.proposal.text || path}”). Not tested as a replacement yet.` : "Not tested yet.", code: path }
        : t.ok ? { word: `${t.status} OK`, state: "ok", label: `${t.title ? `Page title: “${t.title}”` : "The address answers"}${t.redirects ? `, after ${plural(t.redirects, "redirect")}` : ""}. ${t.ms} ms.`, code: path }
          : { word: t.status ? String(t.status) : t.blocked ? "BLOCKED" : t.error === "TimeoutError" ? "TIMEOUT" : "NO ANSWER", state: "bad", label: sentence(t.summary), code: path };
  return { now: { word: link.word, label: link.reason, code: link.path }, after };
}

const finding = (name) => S.now.report.findings.find((f) => f.check === name);

/** The place of the problem, drawn only from what the check really received. */
function fragment(r) {
  const link = current(r), http = finding("http"), item = r.items[S.item];
  const chip = (text, code) => h("span", { class: code ? "chip mono" : "chip", id: "chip" }, ["a", "b", "c", "d"].map((c) => h("i", { class: c })), h("b", {}, text), link?.tag === "a" && icon("up", 14));
  let body, note;
  if (r.stage === "Page") {
    const others = (r.working || []).filter((w) => w.text).slice(0, 7);
    body = h("div", { class: "sheet" }, h("p", { class: "tab" }, icon("page", 14), S.now.page.title || "No title"),
      h("p", { class: "h1" }, S.now.page.h1 || S.now.page.title || S.now.page.host),
      others.length > 0 && h("p", { class: "links" }, others.map((w) => h("span", {}, w.text))),
      chip(link ? link.text || link.now : item && r.items.length > 1 ? item.now : r.now.code, !link?.text));
    note = link ? "Drawn from the page's own title, heading and link texts. Not a picture of the page." : "Drawn from the page's own title and heading. Not a picture of the page.";
  } else if (r.stage === "Protection") {
    const sent = Object.entries(http?.data.headers || {}).filter(([k]) => k !== r.now.code.split(":")[0].toLowerCase());
    body = h("div", { class: "sheet answer" }, h("p", { class: "tab" }, icon("page", 14), "The server's answer"),
      h("pre", {}, `HTTP ${http?.data.status ?? ""}\n` + sent.slice(0, 9).map(([k, v]) => `${k}: ${v}`).join("\n")), chip(r.now.code, true));
    note = "The headers of this check, as they were received.";
  } else {
    const steps = stages(S.now.report.findings, true).filter((s) => ["ok", "warn", "fail"].includes(s.state));
    body = h("div", { class: "sheet answer" }, h("p", { class: "tab" }, icon("page", 14), "The way so far"),
      h("pre", {}, [`Address: ${S.now.report.target}`, ...steps.filter((s) => s.name !== r.stage).map((s) => `${s.name}: ${s.text}`)].join("\n")), chip(r.evidence, true));
    note = "How far this check came.";
  }
  return h("figure", { class: "fragment" },
    h("p", { class: "place" }, icon("page", 16), h("span", {}, S.now.page.path),
      !isSample() && http?.data.status && h("a", { href: S.now.page.url, target: "_blank", rel: "noopener noreferrer", "aria-label": "Open the page in a new tab" }, icon("out", 15))),
    h("div", { class: "frame" }, corners(), body), h("figcaption", {}, note));
}

const size = (word) => (word.length <= 4 ? "xl" : word.length <= 7 ? "l" : word.length <= 11 ? "m" : "s");
const step = (by) => { const all = rows(), i = all.findIndex((r) => r.key === rowAt().key); S.item = 0; location.hash = "#paths/" + all[(i + by + all.length) % all.length].key; };

function strip(r) {
  const at = STAGES.findIndex((s) => s.name === r.stage);
  return h("ol", { class: "strip", "aria-label": `This problem is at stage ${at + 1} of 7: ${r.stage}` }, stages(S.now.report.findings, true).map((s, i) =>
    h("li", { "data-state": i === at ? "here" : ["skip", "none"].includes(s.state) ? s.state : s.problems ? "off" : "past" }, h("i", {}), s.name)));
}

const pathsView = {
  crumb: () => h("a", { href: "#problems", class: "backlink" }, icon("back", 16), S.now.page.host),
  title: () => rowAt().title,
  tools() {
    const n = rows().findIndex((r) => r.key === rowAt().key) + 1;
    return [h("div", { class: "pager" }, h("button", { type: "button", id: "prev", "aria-label": "Previous problem", onclick: () => step(-1) }, icon("left", 16)),
      h("span", {}, `${pad(n)} / ${pad(rows().length)}`),
      h("button", { type: "button", id: "next", "aria-label": "Next problem", onclick: () => step(1) }, icon("right", 16))),
    segmented("View", [["map", "Map"], ["list", "List"]], S.mode, (m) => { S.mode = m; })];
  },
  desk() {
    const r = rowAt();
    if (S.mode === "list") return this.list(r);
    const { now, after } = ends(r), many = (r.links || r.items).length > 1 && !(r.items[0] || {}).key;
    return [strip(r), h("div", { class: "map", id: "map" },
      svg("svg", { class: "wires", "aria-hidden": "true" }),
      fragment(r),
      h("span", { class: "fork", id: "fork" }, icon("fork", 24)),
      h("div", { class: "end now" }, h("span", { class: "node", id: "to-now" }, icon("cross", 22)),
        h("div", {}, h("strong", { class: `big ${size(now.word)}` }, now.word), h("p", {}, now.label), h("code", {}, now.code))),
      h("div", { class: "end after", "data-state": after.state }, h("span", { class: "node", id: "to-after" }, { ok: icon("check", 22), bad: icon("cross", 22) }[after.state]),
        h("div", {}, h("strong", { class: `big ${size(after.word)}` }, after.word), h("p", {}, after.label), after.code && h("code", {}, after.code),
          !r.links && h("p", { class: "advice" }, r.change, r.caution && [" ", h("b", {}, "Careful: "), r.caution])))),
    h("div", { class: "under" }, many ? h("div", { class: "pager small" }, h("button", { type: "button", id: "item-prev", "aria-label": "Previous element", onclick: () => { S.item = (S.item + r.items.length - 1) % r.items.length; render(); } }, icon("left", 14)),
      h("span", {}, `${S.item + 1} of ${r.items.length}${r.more ? ` shown, ${r.more} more` : ""}`),
      h("button", { type: "button", id: "item-next", "aria-label": "Next element", onclick: () => { S.item = (S.item + 1) % r.items.length; render(); } }, icon("right", 14))) : h("span", {}),
    h("p", { class: "legend" }, h("span", { class: "is-now" }, "Now"), h("span", { class: after.state === "ok" ? "is-ok" : "is-plan" }, after.state === "ok" ? "Tested" : "Proposed")))];
  },
  list(r) {
    if (r.links) return h("div", { class: "scroll" }, h("table", { class: "changes links" },
      h("thead", {}, h("tr", {}, ["Link or file", "Address now", "Answer", "Proposed address", "Test", ""].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, r.links.map((l, i) => {
        const t = tested(l), path = typedPath(l);
        return h("tr", {}, h("td", {}, l.text || l.kind), h("td", { class: "mono", "data-label": "Now" }, l.path), h("td", { "data-label": "Answer" }, h("span", { class: "tone-bad" }, l.word)),
          h("td", { class: "mono", "data-label": "Proposed" }, path || "none similar"), h("td", { "data-label": "Test" }, t ? h("span", { class: t.ok ? "tone-ok" : "tone-bad" }, t.status ? `${t.status}${t.ok ? " OK" : ""}` : "No answer") : "Not tested"),
          h("td", {}, h("button", { type: "button", class: "text", onclick: () => { S.item = i; S.mode = "map"; render(); } }, "Open on the map")));
      }))),
    r.working.length > 0 && h("table", { class: "changes links other" }, h("thead", {}, h("tr", {}, ["Working links on this page", "Address", ""].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, r.working.map((w) => h("tr", {}, h("td", {}, w.text || "without text"), h("td", { class: "mono" }, w.path),
        h("td", {}, h("button", { type: "button", class: "text", onclick: () => { S.typed[current(r).path] = w.path; S.mode = "map"; render(); } }, "Propose this")))))));
    const letter = !r.items.length && r.snippets[0];
    if (letter) return h("div", { class: "letter" }, h("h2", {}, letter.for), h("pre", { class: "raw" }, letter.one), h("p", { class: "aside" }, r.change, " ", r.caution));
    const items = r.items.length ? r.items : [{ now: r.now.code, after: r.after.code }];
    return [h("div", { class: "scroll" }, h("table", { class: "changes" },
      h("thead", {}, h("tr", {}, ["Now", r.remove ? "Find and delete" : "Change to", ""].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, items.map((x) => h("tr", {}, h("td", { class: "mono", "data-label": "Now" }, x.now), h("td", { class: "mono", "data-label": r.remove ? "Delete" : "Change to" }, x.after),
        h("td", {}, h("button", { type: "button", class: "text", onclick: (e) => copy(x.after, e.currentTarget) }, "Copy"))))))),
    r.more ? h("p", { class: "aside" }, `${r.more} more of the same kind on the page: SiteDoctor lists the first ${items.length}.`) : null,
    h("p", { class: "aside" }, r.change, " ", r.caution)];
  },
  after: draw,
  bar() {
    if (busy()) return busyBar();
    const r = rowAt(), link = current(r);
    return link ? this.linkBar(r, link) : this.copyBar(r);
  },
  linkBar(r, link) {
    const run = () => testPath(link);
    const input = h("input", { id: "path", type: "text", list: "working", autocomplete: "off", autocapitalize: "off", spellcheck: "false", "aria-label": "Proposed address on the same site",
      placeholder: "/the-right-address", value: typedPath(link),
      oninput: () => { S.typed[link.path] = input.value.trim(); button.replaceWith(button = next()); redraw(); },
      onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); run(); } } });
    const html = () => link.now.replace(/(href|src)="[^"]*"/, () => `${link.now.match(/(href|src)=/)[1]}="${attr(typedPath(link))}"`);
    const next = () => (tested(link)?.ok ? mainButton("Copy new link", "copy", (e) => copy(html(), e.currentTarget)) : mainButton("Test path", "play", run, { disabled: S.testing === link.path }));
    let button = next();
    return [lead("fork brief", tested(link)?.ok ? "The path works" : link.tag === "a" ? "Replace link" : "Replace address", tested(link)?.ok ? "Put the new link into the page" : "A real request, nothing is changed"),
      h("label", { class: "field" }, h("span", {}, S.now.page.host), input,
        h("datalist", { id: "working" }, (r.working || []).map((w) => h("option", { value: w.path }, w.text)))), button];
  },
  copyBar(r) {
    const all = S.mode === "list", names = r.snippets.map((s) => s.for);
    const s = r.snippets.find((x) => x.for === S.server) || r.snippets[0];
    if (!s) return [lead("fork", r.title, "No ready text for this one"), h("p", { class: "field still" }, r.evidence), mainButton("Next problem", "right", () => step(1))];
    const own = !all && s.for === "HTML" && r.items[S.item] ? r.items[S.item].after : null;
    const text = own || (all ? s.all : s.one), open = /\[[^\]=]*[a-z] [^\]]*\]/.test(text);
    const what = r.remove ? "Find and delete" : names[0].startsWith("Message") ? "Message to your host" : s.for === "HTML" ? (all && r.items.length > 1 ? `HTML, all ${r.items.length}` : "HTML") : all && r.items.length > 1 ? `${s.for}, all ${r.items.length} headers` : s.for;
    return [lead(r.remove ? "cross" : "copy", what, open ? "Fill in the part in [brackets]" : r.remove ? "Remove this line" : s.for === "_headers" ? "Netlify, Cloudflare Pages" : "Ready to paste"),
      names.length > 1 && h("div", { class: "segmented light", role: "group", "aria-label": "Server" }, names.map((n) => h("button", { type: "button", id: `for-${n}`, "aria-pressed": String(n === s.for), onclick: () => { S.server = n; render(); } }, n))),
      h("pre", { class: "field code", tabindex: "0", "aria-label": "Text to copy" }, text), mainButton("Copy", "copy", (e) => copy(text, e.currentTarget))];
  },
};

function redraw() { $("#desk").replaceChildren(...[pathsView.desk()].flat(9).filter(Boolean)); if (S.mode === "map") draw(); }

async function testPath(link) {
  const path = typedPath(link);
  if (!path) return $("#path").focus();
  S.testing = link.path;
  render();
  const where = S.source.kind === "sample" ? `sample=${S.source.version}` : `url=${encodeURIComponent(S.now.page.url)}`;
  try {
    S.tests[link.path + " " + path] = await (await call(`/api/path?${where}&path=${encodeURIComponent(path)}`)).json();
  } catch (e) {
    S.tests[link.path + " " + path] = { ok: false, status: null, summary: e.message };
  }
  S.testing = "";
  render();
  const t = tested(link);
  say(t.ok ? `The path works: ${t.status}` : `The path does not work. ${t.summary}`);
  $("#main")?.focus();
}

/** Lines between the real positions of the elements, so they fit every width. */
function draw() {
  const map = $("#map");
  if (!map) return;
  const box = map.getBoundingClientRect(), wires = map.querySelector(".wires");
  const at = (id) => { const r = $(id).getBoundingClientRect(); return { x: r.left - box.left + r.width / 2, y: r.top - box.top + r.height / 2, w: r.width / 2, h: r.height / 2 }; };
  const chip = at("#chip"), fork = at("#fork"), now = at("#to-now"), after = at("#to-after"), down = narrow.matches;
  const state = map.querySelector(".after").dataset.state;
  wires.setAttribute("viewBox", `0 0 ${box.width} ${box.height}`);
  let link, bad, good, arrows, hatch;
  if (down) {
    link = bend([[chip.x, chip.y + chip.h + 6], [chip.x, fork.y - fork.h - 12], [fork.x, fork.y - fork.h - 12], [fork.x, fork.y - fork.h]], 12);
    bad = bend([[fork.x - fork.w, fork.y], [now.x, fork.y], [now.x, now.y - now.h]], 22);
    good = bend([[fork.x + fork.w, fork.y], [after.x, fork.y], [after.x, after.y - after.h]], 22);
    arrows = [];
    hatch = "";
  } else {
    const mid = fork.x + (now.x - fork.x) * 0.31, y1 = fork.y - Math.max(46, (fork.y - now.y) * 0.32);
    link = bend([[chip.x + chip.w + 6, chip.y], [fork.x, chip.y], [fork.x, fork.y + (chip.y > fork.y ? fork.h : -fork.h)]], 34);
    bad = bend([[fork.x, fork.y - fork.h], [fork.x, y1], [mid, y1], [mid, now.y], [now.x - now.w, now.y]], 40);
    good = `M${fork.x + fork.w * 0.72} ${fork.y + fork.h * 0.72}Q${fork.x + fork.w + 34} ${after.y} ${fork.x + fork.w + 100} ${after.y}H${after.x - after.w}`;
    arrows = [[(mid + now.x) / 2 - 12, now.y], [(fork.x + after.x) / 2 + 40, after.y]];
    hatch = [0, 1, 2, 3].map((i) => `M${now.x - now.w - 46 + i * 11} ${now.y + 7}l8 -14`).join("");
  }
  wires.replaceChildren(
    svg("path", { d: link, class: "w-link" }),
    svg("path", { d: bad, class: "w-now", pathLength: 1 }),
    svg("path", { d: good, class: "w-plan" }),
    ...(state === "ok" || state === "bad" ? [svg("path", { d: good, class: state === "ok" ? "w-ok" : "w-now", pathLength: 1 })] : []),
    ...(hatch ? [svg("path", { d: hatch, class: "w-hatch" })] : []),
    ...arrows.filter((_, i) => !i || state === "ok").map(([x, y]) => svg("path", { d: `M${x - 8} ${y}h15m-5 -5l5 5l-5 5`, class: "w-arrow" })));
}

/** A line through the points with round corners. */
function bend(p, r) {
  let d = `M${p[0][0]} ${p[0][1]}`;
  for (let i = 1; i < p.length - 1; i++) {
    const [a, b, c] = [p[i - 1], p[i], p[i + 1]];
    const toward = (from, to) => { const dx = to[0] - from[0], dy = to[1] - from[1], n = Math.hypot(dx, dy) || 1, k = Math.min(r, n / 2) / n; return [from[0] + dx * k, from[1] + dy * k]; };
    const s = toward(b, a), e = toward(b, c);
    d += `L${s[0]} ${s[1]}Q${b[0]} ${b[1]} ${e[0]} ${e[1]}`;
  }
  return d + `L${p.at(-1)[0]} ${p.at(-1)[1]}`;
}

/* ---- 4. compare --------------------------------------------------------------------------------------------------- */

const GROUPS = [["fixed", "Fixed"], ["new", "New"], ["open", "Still open"]];
const URGENT = ["new", "open", "fixed"]; // in the table: first what needs work

const compareView = {
  crumb: () => (S.now.changes ? `${S.now.changes.since} and ${S.now.report.checked}` : `First run: ${S.now.report.checked}`),
  title: () => (busy() ? "Checking again" : S.now.changes ? "What has changed" : "Compare two runs"),
  tools() {
    const c = S.now.changes;
    return !busy() && (c ? segmented("Result", [["all", "All", c.fixed.length + c.new.length + c.open.length], ...GROUPS.map(([id, t]) => [id, t, c[id].length])], S.group, (g) => { S.group = g; })
      : sideButton("Compare with a saved report", "open", openEarlier, { class: "side dark", id: "open" }));
  },
  desk() {
    if (busy()) return route(stages(S.run.findings, false));
    const failed = S.run?.error && h("div", { class: "notice", role: "alert" }, icon("cross", 22), h("p", {}, S.run.error));
    const c = S.now.changes, n = rows().length;
    if (!c) return [failed, h("div", { class: "lanes" },
      h("div", { class: n ? "lane bad" : "lane good" }, h("strong", { class: "big xl" }, String(n)), h("p", {}, h("b", {}, n === 1 ? "problem in the first run" : "problems in the first run"), S.now.report.checked)),
      h("i", { class: "gap", "aria-hidden": "true" }),
      h("div", { class: "lane plan" }, h("strong", { class: "big xl" }, "?"), h("p", {}, h("b", {}, "after the repair"),
        isSample() ? "The sample has a repaired version: the same shop at the same address, after the changes." : "Repair the site, then check the same address again."))),
    n > 0 && h("section", { class: "watch" }, h("h2", {}, "The second run looks for each of these"), h("ol", {}, rows().map((r, i) => h("li", {}, h("span", {}, pad(i + 1)), r.title))))];
    const items = URGENT.flatMap((id) => (S.group === "all" || S.group === id ? c[id].map((x) => ({ ...x, id, t: GROUPS.find(([g]) => g === id)[1] })) : []));
    return [failed, h("div", { class: "sums" }, GROUPS.map(([id, t]) => h("p", { "data-group": id, "data-zero": String(!c[id].length) }, h("strong", { class: "big" }, String(c[id].length)), t))),
      h("div", { class: "scroll" }, h("table", { class: "compare" },
        h("thead", {}, h("tr", {}, ["Result", "Problem", "Stage", "Before", "Now"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", {}, items.length ? items.map((x) => h("tr", { "data-group": x.id }, h("td", {}, h("span", { class: "change" }, h("i", {}), x.t)), h("td", { class: "what" }, x.id === "fixed" ? h("span", {}, x.title) : h("a", { href: "#paths/" + x.key }, x.title)),
          h("td", { class: "stage" }, x.stage), h("td", { class: "seen" }, x.was || "not there"), h("td", { class: "seen" }, x.now || "solved")))
          : h("tr", { class: "none" }, h("td", { colspan: 5 }, "Nothing in this group.")))))];
  },
  bar() {
    if (busy()) return busyBar();
    const c = S.now.changes, again = () => check(S.source.kind === "sample" ? { kind: "sample", version: "after", path: S.source.path } : { kind: "site" }, S.now.report.target);
    if (c) return [lead(c.new.length || c.open.length ? "fork" : "check", c.open.length ? `${c.fixed.length} fixed, ${c.open.length} still open` : `${c.fixed.length} fixed`, c.new.length ? `${plural(c.new.length, "new problem")} since then` : "Nothing new"),
      h("p", { class: "field still" }, S.now.report.target), S.source.kind !== "sample" && sideButton("Check again", "again", again),
      mainButton("Open the report", "right", () => { location.hash = "#report"; })];
    return [lead("again", isSample() ? "Check the repaired shop" : "Check again", "The same seven steps"), h("p", { class: "field still" }, S.now.report.target),
      mainButton(isSample() ? "Check repaired shop" : "Check again", "play", again)];
  },
};

/* ---- 5. report ---------------------------------------------------------------------------------------------------- */

const FORMATS = { md: ["Markdown", "text/markdown", "For a ticket or an e-mail"], json: ["JSON", "application/json", "To compare with a later check"], csv: ["CSV", "text/csv", "The problems, for a spreadsheet"] };
const ofSite = () => Boolean(S.site && (S.scope === "site" || !S.now));
const formats = () => (ofSite() ? SITE_FORMATS : FORMATS);
const fileName = () => {
  const [host, when] = ofSite() ? [S.site.host, S.site.checked] : [S.now.page.host, S.now.report.checked];
  const name = `sitedoctor-${host.replace(/[^\w.-]+/g, "-")}-${when.slice(0, 16).replace(/[^\d]+/g, "-")}`;
  return ofSite() ? { xml: "sitemap.xml", pages: `${name}-pages.csv`, csv: `${name}-site.csv` }[S.format] || `${name}-site.${S.format}` : `${name}.${S.format}`;
};

function save() {
  const type = formats()[S.format][1];
  const text = (type === "text/csv" ? "\ufeff" : "") + (ofSite() ? S.site : S.now).files[S.format]; // the mark lets Excel read the letters
  const url = URL.createObjectURL(new Blob([text], { type: type + ";charset=utf-8" }));
  h("a", { href: url, download: fileName() }).click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
  say(`Saved ${fileName()}`);
}

const reportView = {
  crumb: () => (ofSite() ? S.site.host : `${S.now.page.host}${S.now.page.path}`),
  title: () => "Report",
  tools: () => [S.site && S.now && segmented("Report about", [["page", "This page"], ["site", "The whole site"]], ofSite() ? "site" : "page", (scope) => { S.scope = scope; }),
    sideButton("Print", "print", () => print(), { class: "side dark", id: "print" })],
  desk() {
    if (ofSite()) return sitePaper();
    const { report, changes, counts, not_checked: open } = S.now, all = rows();
    return h("article", { class: "paper" },
      h("header", {}, h("p", {}, "SiteDoctor report"), h("h2", {}, report.target), h("p", {}, `Checked ${report.checked}`), report.note && h("p", { class: "note" }, report.note)),
      h("p", { class: "total" }, all.length ? h("b", {}, `${plural(all.length, "problem")}: ${[counts.fail && plural(counts.fail, "failure"), counts.warn && plural(counts.warn, "warning")].filter(Boolean).join(", ")}`) : h("b", {}, "No problems found by these checks")),
      h("h3", {}, "The way to the page"),
      h("table", {}, h("tbody", {}, stages(report.findings, true).map((s) => h("tr", {}, h("th", { scope: "row" }, s.name), h("td", {}, { ok: "OK", warn: "Warning", fail: "Failure", cut: "Stops here", skip: "Not reached", none: "Not used" }[s.state]), h("td", {}, s.state === "skip" ? "" : s.text))))),
      changes && [h("h3", {}, `Changes since ${changes.since}`), GROUPS.map(([id, t]) => h("div", { class: "group" }, h("p", {}, h("b", {}, `${t}: ${changes[id].length}`)),
        id !== "fixed" || changes[id].length < 25 ? h("ul", {}, changes[id].map((x) => h("li", {}, x.title))) : null))],
      all.length > 0 && [h("h3", {}, "Problems, the cause first"),
        h("ol", { class: "entries" }, all.map((r) => h("li", {}, h("p", {}, h("b", {}, r.title), ` ${SEVERITY[r.status]}, ${r.stage}. ${r.where}.`), h("pre", {}, r.evidence + (r.more ? ` and ${r.more} more` : "")), h("p", {}, r.change, r.caution && ` Careful: ${r.caution}`))))],
      h("h3", {}, "Not checked"), h("ul", {}, open.map((t) => h("li", {}, t))));
  },
  bar() {
    if (busy()) return busyBar();
    const all = formats();
    if (!all[S.format]) S.format = "md";
    return [lead("down", all[S.format][0], all[S.format][2]),
      h("div", { class: "segmented light", role: "group", "aria-label": "File format" }, Object.entries(all).map(([id, [t]]) => h("button", { type: "button", id: `as-${id}`, "aria-pressed": String(id === S.format), onclick: () => { S.format = id; render(); } }, t))),
      h("p", { class: "field still" }, fileName()), mainButton("Download", "down", save)];
  },
};

/* ---- frame --------------------------------------------------------------------------------------------------------- */

const VIEWS = { check: checkView, problems: problemsView, paths: pathsView, site: siteView, compare: compareView, report: reportView };
const TABS = [["check", "Check"], ["problems", "Problems"], ["paths", "Paths"], ["site", "Site"], ["compare", "Compare"], ["report", "Report"]];

const say = (text) => { $("#say").textContent = text; };
const put = (id, content) => $(id).replaceChildren(...[content].flat(9).filter((x) => x !== null && x !== undefined && x !== false && x !== ""));

/** Is there anything to show on this screen? */
const usable = (id) => id === "check" || (["site", "report"].includes(id) ? Boolean(S.now || S.site) : Boolean(S.now) && (id !== "paths" || rows().length > 0));

function render() {
  const view = VIEWS[S.view], focused = document.activeElement?.id;
  document.body.dataset.view = S.view;
  document.body.dataset.mode = S.view === "paths" ? S.mode : "";
  document.body.dataset.result = S.now ? "yes" : "no";
  put("#tabs", TABS.map(([id, text]) => {
    const on = (id === "check" && !siteBusy()) || (!busy() && usable(id)) || id === S.view;
    return h("a", { href: on ? (id === "paths" ? "#paths/" + (S.key || rows()[0]?.key || "") : "#" + id) : null, "aria-current": id === S.view ? "page" : null, "aria-disabled": on ? null : "true" },
      text, id === "problems" && S.now && h("i", {}, String(rows().length)), id === "site" && S.site && h("i", {}, String(S.site.pages.length)));
  }));
  put("#origin", isSample() || S.run?.source?.kind === "sample" ? h("span", { class: "tag" }, "Sample data") : "");
  put("#crumb", view.crumb());
  put("#title", view.title());
  document.title = `${view.title()} · SiteDoctor`;
  put("#tools", view.tools());
  put("#desk", view.desk());
  put("#bar", view.bar());
  view.after?.();
  if (focused) document.getElementById(focused)?.focus({ preventScroll: true });
}

/** One more finding has arrived: the route and the bar text move on, the Cancel button stays where it is. */
function progress() {
  put("#title", VIEWS[S.view].title());
  put("#desk", VIEWS[S.view].desk());
  $("#bar .lead").replaceWith(busyBar()[0]);
  $("#bar .field").textContent = S.run.target;
}

function follow() {
  const [view, key] = location.hash.slice(1).split("/");
  if (siteBusy() && view !== "site") return location.replace("#site");
  const known = VIEWS[view] && (usable(view) || siteBusy());
  if (!known && location.hash && location.hash !== "#check") return location.replace("#check");
  S.view = known ? view : "check";
  if (view === "paths") S.key = rows().some((r) => r.key === decodeURIComponent(key || "")) ? decodeURIComponent(key) : rows()[0].key;
  if (S.run?.done && S.view !== (S.run.site ? "site" : "check")) S.run = null;
  render();
  $("#desk").scrollTop = 0;
}

$("#find").addEventListener("click", openFind);
$("#find kbd").textContent = isMac ? "⌘K" : "Ctrl K";

document.addEventListener("keydown", (e) => {
  if (document.querySelector("dialog.find[open]")) return;
  if (e.metaKey || e.ctrlKey || e.altKey || busy() || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
  const list = visible(), i = list.findIndex((r) => r.key === S.key);
  if (S.view === "site" && S.site) {
    const all = siteItems(), at = all.findIndex((x) => x.url === S.at), to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[e.key];
    if (to !== undefined && all.length) { e.preventDefault(); selectAddress(all[Math.max(0, Math.min(all.length - 1, to))].url, true); }
    if (e.key === "/") { e.preventDefault(); $("#filter").focus(); }
  } else if (S.view === "problems" && list.length) {
    const to = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: list.length - 1 }[e.key];
    if (to !== undefined) { e.preventDefault(); select(list[Math.max(0, Math.min(list.length - 1, to))].key, true); }
    if (e.key === "Enter" && !e.target.closest("button, a")) toPath();
    if (e.key === "/") { e.preventDefault(); $("#filter").focus(); }
  } else if (S.view === "paths") {
    if (e.key === "ArrowRight") step(1);
    if (e.key === "ArrowLeft") step(-1);
    if (e.key === "Escape") location.hash = "#problems";
  }
});

addEventListener("hashchange", follow);
addEventListener("resize", () => { if (S.view === "paths" && S.mode === "map") draw(); });
narrow.addEventListener("change", render);

restore();
S.address = new URLSearchParams(location.search).get("url") || (S.now && S.source?.kind !== "sample" ? S.now.report.target : ""); // a link only fills in the field
const opensSample = location.hash === "#sample"; // a link to the sample; an address of a site is never checked by a link
if (opensSample) history.replaceState(null, "", location.pathname + location.search);
follow();
if (opensSample) trySample();
else if (S.view === "check") $("#address")?.focus();
