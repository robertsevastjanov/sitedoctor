"use strict";
/* The screen for a whole site: the pages by their distance from the start, the problems, and the places to repair.
   Loaded before app.js and uses its helpers (h, icon, S, call, …) once a screen is drawn. The groups, texts and files
   come from the Python side (sitedoctor/site.py). */

const LEVELS = { fail: "Failure", warn: "Warning", note: "Note" };
const siteMark = (status) => h("span", { class: "mark", "data-status": status }, LEVELS[status]);
const places = (n) => plural(n, "place");
const siteBusy = () => busy() && S.run.site;
const LINKED = ["site.broken", "site.server", "site.loop", "site.chain", "site.moved"]; // the repair is on the page with the link

/** What the table shows: every page, or the places of one problem. */
function siteItems() {
  const group = S.site.groups.find((g) => g.key === S.group2), t = S.filter2.trim().toLowerCase();
  const all = group ? group.items.map((x) => ({ ...x, group })) : S.site.pages;
  return all.filter((x) => !t || [x.path, x.title, x.evidence, ...(group && LINKED.includes(group.key) ? x.from.map((f) => f.path + " " + f.text) : [])].join(" ").toLowerCase().includes(t));
}

async function checkSite(source, address) {
  if (busy()) return;
  const run = { site: true, source, target: address, findings: [], met: [], asked: 0, waiting: 0, done: false, error: "", abort: new AbortController() };
  S.run = run;
  render();
  $("#main")?.focus();
  try {
    const res = await call(source.kind === "sample" ? `/api/sample-site?version=${source.version}` : `/api/site?url=${encodeURIComponent(address)}`, { signal: run.abort.signal });
    let record = null;
    for await (const line of lines(res)) {
      if (line.check) throw new Error(line.summary);
      if (line.site) { record = line.site; break; }
      Object.assign(run, { asked: line.asked, waiting: line.waiting });
      if (line.last) run.met.push(line.last);
      progress();
    }
    if (!record || !record.pages.length) throw new Error("The site gave no page that can be read.");
    const same = S.site && (source.kind === "sample" ? S.site.note && source.version === "after" : hostOf(S.site.target) === hostOf(record.target));
    await takeSite(record, same ? S.site.record : null, source);
    say(siteView.title());
  } catch (e) {
    run.cancelled = e.name === "AbortError";
    run.error = run.cancelled ? "Cancelled. No further request is made." : sentence(e.message);
    say(run.error);
  }
  run.done = true;
  if (!run.error) S.run = null;
  render();
  $("#main")?.focus();
}

async function takeSite(site, earlier, source) {
  const res = await call("/api/site-report", { method: "POST", body: JSON.stringify({ site, earlier, sample: source.kind === "sample" }) });
  S.site = await res.json();
  Object.assign(S, { siteSource: source, group2: S.site.groups[0]?.key || "", at: "", filter2: "", scope: "site" });
  keep();
}

/* the pages by distance: one tile for a page, one for an address that does not open */

const bad = (r) => !r.kind || typeof r.status !== "number" || r.status >= 400;

function steps(tiles, act) {
  const cols = new Map();
  for (const t of tiles) {
    const at = t.depth < 0 ? 99 : Math.min(t.depth, 6);
    if (!cols.has(at)) cols.set(at, []);
    cols.get(at).push(t);
  }
  const name = (d) => (d === 0 ? "Start" : d === 99 ? "Only in the sitemap" : d === 6 ? "6 clicks or more" : plural(d, "click"));
  return h("ol", { class: "steps", "aria-label": "Pages by their distance from the start" }, [...cols].sort(([a], [b]) => a - b).map(([d, list]) =>
    h("li", { style: null, "data-far": d === 99 ? "yes" : null }, h("p", {}, h("b", {}, name(d)), String(list.length)),
      h("div", { class: "tiles" }, list.map((t) => (act
        ? h("button", { type: "button", class: "tile", "data-worst": t.worst, "data-url": t.url, title: t.path, "aria-label": `${t.path}, ${t.worst ? LEVELS[t.worst].toLowerCase() : "in order"}`, onclick: () => act(t) })
        : h("i", { class: "tile", "data-worst": t.worst, title: t.path })))))));
}

function siteTiles() {
  const dead = new Map();
  for (const g of S.site.groups) if (["site.broken", "site.server", "site.loop"].includes(g.key)) for (const x of g.items) dead.set(x.url, { url: x.url, path: x.path, worst: "fail", dead: g.key });
  const at = new Map([...S.site.record.pages, ...S.site.record.others].map((r) => [r.url, r.depth]));
  return [...S.site.pages, ...[...dead.values()].filter((d) => !S.site.pages.some((p) => p.url === d.url)).map((d) => ({ ...d, depth: at.get(d.url) ?? 0 }))];
}

const siteView = {
  crumb() {
    if (siteBusy()) return "Reading in progress";
    if (S.run?.site && S.run.error) return S.run.cancelled ? "Cancelled" : "Not read";
    if (!S.site) return S.now ? S.now.page.host : "";
    return `${S.site.host}, read ${S.site.checked} in ${S.site.seconds} s`;
  },
  title() {
    if (siteBusy()) return `Reading ${S.run.target ? hostOf(S.run.target) : "Demo Bakery"}`;
    if (S.run?.site && S.run.error) return S.run.cancelled ? "Reading cancelled" : "This site was not read";
    if (!S.site) return "The whole site";
    const n = S.site.pages.length, left = n - S.site.clean;
    return left ? `${plural(n, "page")}, ${left} with problems` : `${plural(n, "page")}, all in order`;
  },
  tools() {
    if (busy() || !S.site) return null;
    const fixed = S.site.note && S.siteSource.version !== "after";
    return [h("input", { id: "filter", type: "search", placeholder: "Filter", "aria-label": "Filter the addresses", value: S.filter2, oninput: (e) => { S.filter2 = e.target.value; siteList(); } }),
      sideButton(S.site.note ? (fixed ? "Read the repaired shop" : "Read the sample again") : "Read again", "again",
        () => checkSite(S.site.note ? { kind: "sample", version: fixed ? "after" : "before" } : { kind: "site" }, S.site.target), { class: "side dark", id: "again" })];
  },
  desk() {
    if (siteBusy()) return [steps(S.run.met.filter((r) => r.kind === "page" || bad(r)).map((r) => ({ ...r, path: r.url, worst: bad(r) ? "fail" : "" }))),
      h("p", { class: "count", role: "status" }, h("strong", { class: "big" }, String(S.run.met.filter((r) => r.kind === "page").length)), " pages read", h("span", {}, `${S.run.asked} requests made, ${S.run.waiting} addresses waiting`))];
    const failed = S.run?.site && S.run.error && h("div", { class: S.run.cancelled ? "notice calm" : "notice", role: "alert" }, icon(S.run.cancelled ? "stop" : "cross", 22), h("p", {}, S.run.error));
    if (!S.site) return [failed, h("section", { class: "plan2" }, h("h2", {}, "What happens"), h("dl", {},
      h("dt", {}, "Start"), h("dd", {}, S.now ? S.now.page.url : "The page that was checked"),
      h("dt", {}, "Way"), h("dd", {}, "Follows links on this site only, then looks at pages only the sitemap knows"),
      h("dt", {}, "Limit"), h("dd", {}, "50 pages, 200 requests or 90 seconds, one request after another"),
      h("dt", {}, "Rules"), h("dd", {}, "Obeys robots.txt, also the pause it asks for"),
      h("dt", {}, "Finds"), h("dd", {}, "Broken links, redirects in a row, repeated titles, pages no link leads to, and the page problems of every page")))];
    const total = S.site.groups.reduce((n, g) => n + g.items.length, 0), pick = (key) => () => { S.group2 = key; S.at = ""; S.filter2 = ""; render(); if (narrow.matches) $("table.pages").scrollIntoView(); };
    const row = (key, text, n, mark, was) => h("li", {}, h("button", { type: "button", id: `group-${key || "all"}`, "aria-pressed": String(S.group2 === key), onclick: pick(key) },
      mark || h("span", {}), h("span", { class: "name" }, text), was !== undefined && was !== n && h("small", {}, `was ${was}`), h("i", {}, String(n))));
    const c = S.site.changes;
    return [failed, h("div", { class: "whole" },
      steps(siteTiles(), (t) => { const g = t.dead || ""; S.group2 = g; S.at = t.url; S.filter2 = ""; render(); $("#rows tr[aria-selected=true]")?.scrollIntoView({ block: "nearest" }); }),
      h("nav", { class: "groups", "aria-label": "Problems" }, h("ul", {}, row("", "All pages", S.site.pages.length)),
        h("p", {}, total ? `${plural(S.site.groups.length, "problem")} in ${places(total)}` : "No problems found by these checks"),
        h("ul", {}, S.site.groups.map((g) => row(g.key, g.title, g.items.length, h("span", { class: "mark bare", "data-status": g.status, title: LEVELS[g.status] }, h("span", { class: "sr" }, LEVELS[g.status])), g.before))),
        c && c.fixed.length > 0 && [h("p", {}, `Repaired since ${c.since}`), h("ul", { class: "fixed" }, c.fixed.map((g) => h("li", {}, icon("check", 14), h("span", { class: "name" }, g.title), h("i", {}, String(g.count)))))],
        h("p", {}, "Not checked"), h("ul", { class: "open" }, S.site.not_read.map((t) => h("li", {}, t)))),
      h("div", { class: "scroll" }, h("table", { class: "problems pages", role: "grid", "aria-label": S.group2 ? "Places of this problem" : "Pages" }, h("thead", { id: "cols" }), h("tbody", { id: "rows" }))),
      h("aside", { id: "detail", "aria-label": "Selected address", "aria-live": "polite" }))];
  },
  after: () => S.site && !busy() && siteList(),
  bar() {
    if (busy()) return busyBar();
    const start = () => (isSample() ? checkSite({ kind: "sample", version: S.source.version }, "") : checkSite({ kind: "site" }, S.now ? S.now.page.url : S.site.target));
    if (!S.site) return [lead("list", "The whole site", "Up to 50 pages"), h("p", { class: "field still" }, S.now ? S.now.page.url : ""), mainButton("Read the site", "play", start)];
    const list = siteItems(), n = list.findIndex((x) => x.url === S.at) + 1;
    return [lead("list", n ? `${S.group2 ? "Place" : "Page"} ${n} of ${list.length}` : "Nothing selected", `${S.site.clean} of ${plural(S.site.pages.length, "page")} in order`),
      h("p", { class: "field still" }, n ? list[n - 1].path : ""), mainButton("Open the report", "right", () => { S.scope = "site"; location.hash = "#report"; })];
  },
};

function siteList() {
  const shown = siteItems(), group = S.site.groups.find((g) => g.key === S.group2);
  if (!shown.some((x) => x.url === S.at)) S.at = shown[0]?.url || "";
  const linked = group && LINKED.includes(group.key);
  const cols = group ? ["No.", "Address", "Evidence", linked ? "Linked from" : "Title"] : ["No.", "Address", "Title", "Clicks", "Links to it", "Time", "Problems"];
  document.querySelector("table.pages").dataset.kind = group ? "group" : "all";
  $("#cols").replaceChildren(h("tr", {}, cols.map((t) => h("th", { scope: "col" }, t))));
  const titles = new Map(S.site.pages.map((p) => [p.url, p.title]));
  $("#rows").replaceChildren(...(shown.length ? shown.map((x, i) => h("tr", { "data-key": x.url, "data-status": x.worst || group?.status, onclick: () => selectAddress(x.url) },
    h("td", { class: "no" }, pad(i + 1)), h("td", { class: "what mono" }, h("span", {}, x.path)),
    group ? [h("td", { class: "seen" }, x.evidence), h("td", { class: "where" }, linked ? (x.from[0] ? x.from[0].path + (x.from_total > 1 ? ` and ${x.from_total - 1} more` : "") : "") : titles.get(x.url) || "")]
      : [h("td", { class: "where" }, x.status === 200 ? x.title || "No title" : `Answer ${x.status}`), h("td", { class: "num" }, x.depth < 0 ? "none" : String(x.depth)), h("td", { class: "num" }, String(x.in)),
        h("td", { class: "num" }, `${x.ms} ms`), h("td", {}, x.keys.length ? h("span", { class: "mark", "data-status": x.worst }, String(x.keys.length)) : "")]))
    : [h("tr", { class: "none" }, h("td", { colspan: cols.length }, "No address matches the filter. ", h("button", { type: "button", class: "text", onclick: () => { S.filter2 = ""; render(); } }, "Show all")))]));
  selectAddress(S.at);
}

function selectAddress(url, focus) {
  S.at = url;
  for (const tr of document.querySelectorAll("tr[data-key]")) {
    const on = tr.dataset.key === url;
    tr.setAttribute("aria-selected", String(on));
    tr.tabIndex = on ? 0 : -1;
    if (on && focus) { tr.focus({ preventScroll: true }); tr.scrollIntoView({ block: "nearest" }); }
  }
  for (const t of document.querySelectorAll(".steps button")) t.toggleAttribute("data-here", t.dataset.url === url);
  const x = siteItems().find((i) => i.url === url);
  document.querySelector("tr.more")?.remove();
  $("#detail").replaceChildren();
  if (x) {
    const parts = x.group ? placeDetail(x) : pageDetail(x);
    if (narrow.matches) document.querySelector(`tr[data-key="${CSS.escape(url)}"]`).after(h("tr", { class: "more" }, h("td", { colspan: 7 }, parts)));
    else $("#detail").replaceChildren(...parts.flat(9).filter(Boolean));
  }
  $("#bar").replaceChildren(...[siteView.bar()].flat());
}

/** From one place of the site to the seven stages of that page. */
function checkAlone(url) {
  const sample = Boolean(S.site.note);
  location.hash = "#check";
  setTimeout(() => check(sample ? { kind: "sample", version: S.siteSource.version, path: new URL(url).pathname } : { kind: "site" }, sample ? "" : url));
}
const alone = (url, text = "Check this page alone") => sideButton(text, "up", () => checkAlone(url), { class: "side dark", id: "alone" });

const cameFrom = (from, total) => [h("h3", {}, total ? `${plural(total, "page links", "pages link")} here` : "Links to it"),
  total ? h("ul", { class: "from" }, from.map((f) => h("li", {}, h("code", {}, f.path), f.text && h("span", {}, `“${f.text}”`))), total > from.length && h("li", {}, `and ${total - from.length} more`)) : h("p", {}, "No page that was read links here.")];

const placeDetail = (x) => {
  const g = x.group, linked = LINKED.includes(g.key), to = x.proposal?.path || x.after;
  return [h("h2", {}, g.title), h("p", { class: "facts" }, siteMark(g.status), h("code", {}, x.path)),
    h("h3", {}, "Evidence"), h("pre", { class: "raw" }, x.evidence),
    h("h3", {}, "Why it matters"), h("p", {}, g.why), h("h3", {}, "What to change"), h("p", {}, g.change), g.caution && h("p", { class: "caution" }, h("b", {}, "Careful: "), g.caution),
    linked && x.proposal && h("p", { class: "relation go" }, h("b", {}, `Closest page: ${x.proposal.path}`), x.proposal.text && ` ${x.proposal.text}. `, "A guess from the address: confirm it."),
    linked && to && ready(`href="${attr(to)}"`), !linked && x.after && ready(x.after),
    (linked || g.key === "site.deep") && cameFrom(x.from, x.from_total),
    h("p", { class: "acts" }, linked ? x.from[0] && alone(x.from[0].url, "Check the page with the link") : S.site.pages.some((p) => p.url === x.url && p.status === 200) && alone(x.url))];
};

const ready = (text) => [h("h3", {}, "Ready to paste"), h("pre", { class: "raw" }, text), h("button", { type: "button", class: "text", onclick: (e) => copy(text, e.currentTarget) }, "Copy")];

const pageDetail = (p) => {
  const came = S.site.record.into[p.url] || { total: 0, from: [] };
  return [h("h2", {}, p.title || "Page without a title"), h("p", { class: "facts" }, h("code", {}, p.path), h("span", {}, `Answer ${p.status}`), h("span", {}, `${p.ms} ms`), h("span", {}, `${p.kb} KB of HTML`)),
    h("h3", {}, p.keys.length ? "Problems on this page" : "Problems"),
    p.keys.length ? h("ul", { class: "jump" }, p.keys.map((k) => S.site.groups.find((g) => g.key === k)).map((g) => h("li", {}, h("button", { type: "button", onclick: () => { S.group2 = g.key; S.filter2 = ""; render(); } }, siteMark(g.status), h("span", {}, g.title)))))
      : h("p", {}, "None found by these checks."),
    cameFrom(came.from.map((f) => ({ ...f, path: pathOf(f.url) })), came.total), p.status === 200 && h("p", { class: "acts" }, alone(p.url))];
};
const pathOf = (url) => { const u = new URL(url); return u.pathname + u.search; };

/* the paper version */

const SITE_FORMATS = { md: ["Markdown", "text/markdown", "For a ticket or an e-mail"], csv: ["Problems", "text/csv", "Every place, for a spreadsheet"], pages: ["Pages", "text/csv", "Every page, for a spreadsheet"],
  xml: ["Sitemap", "application/xml", "The pages that may be found"], json: ["JSON", "application/json", "To open here again"] };

const sitePaper = () => {
  const { target, checked, note, groups, pages, clean, changes, not_read: open } = S.site, n = (g) => g.items.length;
  return h("article", { class: "paper" },
    h("header", {}, h("p", {}, "SiteDoctor report, the whole site"), h("h2", {}, target), h("p", {}, `Read ${checked}`), note && h("p", { class: "note" }, note)),
    h("p", { class: "total" }, h("b", {}, `${plural(pages.length, "page")} read, ${clean} without a failure or warning`)),
    h("h3", {}, "Overview"), h("table", {}, h("tbody", {}, groups.map((g) => h("tr", {}, h("th", { scope: "row" }, LEVELS[g.status]), h("td", {}, places(n(g)), g.before !== undefined && g.before !== n(g) ? `, was ${g.before}` : ""), h("td", {}, g.title))))),
    changes && [h("h3", {}, `Repaired since ${changes.since}`), changes.fixed.length ? h("ul", {}, changes.fixed.map((g) => h("li", {}, `${g.title}: ${places(g.count)}`))) : h("p", {}, "No problem has gone completely.")],
    groups.length > 0 && [h("h3", {}, "What to repair"), h("ol", { class: "entries" }, groups.map((g) => h("li", {}, h("p", {}, h("b", {}, g.title), ` ${LEVELS[g.status]}, ${places(n(g))}. ${g.why}`), h("p", {}, g.change, g.caution && ` Careful: ${g.caution}`),
      h("pre", {}, g.items.slice(0, 10).map((x) => `${x.path}   ${x.evidence}${LINKED.includes(g.key) && x.from[0] ? `   on ${x.from[0].path}` : ""}`).join("\n") + (n(g) > 10 ? `\nand ${n(g) - 10} more in the files` : "")))))],
    h("h3", {}, "Not checked"), h("ul", {}, open.map((t) => h("li", {}, t))));
};
