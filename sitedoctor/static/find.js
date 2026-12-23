"use strict";
/* One field for everything (Cmd+K or Ctrl+K): problems, pages, the steps and what can be done on this screen now.
   Nothing happens by typing alone. Uses the helpers of app.js; loaded before it. */

const fold = (text) => String(text ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** 0 = does not fit. Every word must be there; the beginning of the name counts most, then the beginning of a word. */
function score(words, name, more) {
  const title = fold(name), rest = fold(more);
  let sum = 0;
  for (const w of words) {
    const at = title.indexOf(w);
    if (at === 0) sum += 8;
    else if (at > 0) sum += /[\p{L}\p{N}]/u.test(title[at - 1]) ? 3 : 5;
    else if (rest.includes(w)) sum += 1;
    else return 0;
  }
  return sum;
}

function findable() {
  const go = (hash, change) => () => { Object.assign(S, change); if (location.hash === hash) render(); else location.hash = hash; };
  const out = { Actions: [], "Go to": [], Problems: [], "Problems of the site": [], Pages: [] };
  if (S.now) for (const r of rows()) out.Problems.push({ name: r.title, more: `${r.stage} ${r.where} ${r.evidence}`, note: r.stage, run: go("#problems", { key: r.key, filter: { status: "all", stage: "", text: "" } }) });
  if (S.site) {
    for (const g of S.site.groups) out["Problems of the site"].push({ name: g.title, more: g.items.slice(0, 50).map((x) => x.path).join(" "), note: places(g.items.length), run: go("#site", { group2: g.key, at: "", filter2: "" }) });
    for (const p of S.site.pages) out.Pages.push({ name: p.path, more: p.title, note: p.title, run: go("#site", { group2: "", at: p.url, filter2: "" }) });
  }
  for (const [id, text] of TABS) if (usable(id) && id !== S.view) out["Go to"].push({ name: text, more: "", note: "", run: go(id === "paths" ? "#paths/" + (S.key || rows()[0].key) : "#" + id) });
  // what the buttons of this screen do, by the names they have there
  const buttons = [...document.querySelectorAll("#bar .main, #bar .side, #tools .side, #sample")].filter((b, i, all) => !b.disabled && b.offsetParent && all.indexOf(b) === i);
  for (const b of buttons) out.Actions.push({ name: b.textContent.trim(), more: "", note: b.id === "main" ? "Next step" : "", run: () => b.click() });
  return out;
}

const SHOWN = 8;

function openFind() {
  if (busy() || document.querySelector("dialog.find[open]")) return;
  document.querySelector("dialog.find")?.remove(); // one that is closed and not yet gone
  const all = findable();
  let at = 0, flat = [];
  const box = h("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "found", "aria-label": "Search problems, pages and actions", placeholder: "Search problems, pages and actions", autocomplete: "off", spellcheck: "false", maxlength: "200" });
  const list = h("div", { id: "found", role: "listbox", "aria-label": "Results" }), dialog = h("dialog", { class: "find", "aria-label": "Search" }, box, list);
  const mark = () => {
    list.querySelectorAll("[role=option]").forEach((o, i) => { o.setAttribute("aria-selected", String(i === at)); if (i === at) { o.scrollIntoView({ block: "nearest" }); box.setAttribute("aria-activedescendant", o.id); } });
    if (!flat.length) box.removeAttribute("aria-activedescendant");
  };
  const choose = (x) => { dialog.close(); dialog.remove(); x.run(); };
  const draw = () => {
    const words = fold(box.value).split(/\s+/).filter(Boolean);
    flat = [];
    const groups = Object.entries(all).map(([title, items]) => {
      const fit = words.length ? items.map((x) => ({ x, s: score(words, x.name, x.more) })).filter((y) => y.s).sort((a, b) => b.s - a.s).map((y) => y.x) : items;
      return { title, fit, shown: fit.slice(0, words.length ? SHOWN : 4) };
    }).filter((g) => g.fit.length);
    if (words.length) groups.sort((a, b) => score(words, b.fit[0].name, b.fit[0].more) - score(words, a.fit[0].name, a.fit[0].more));
    list.replaceChildren(...(groups.length ? groups.map((g) => h("div", { role: "group", "aria-label": g.title }, h("p", { "aria-hidden": "true" }, g.title, g.fit.length > g.shown.length && h("span", {}, `${g.shown.length} of ${g.fit.length}`)),
      g.shown.map((x) => { const i = flat.push(x) - 1; return h("div", { role: "option", id: `found-${i}`, onclick: () => choose(x), onmousemove: () => { if (at !== i) { at = i; mark(); } } }, h("span", {}, x.name), h("small", {}, x.note)); })))
      : [h("p", { class: "nothing" }, "Nothing fits. Try a part of the address or of the problem.")]));
    at = 0;
    mark();
  };
  box.addEventListener("input", draw);
  box.addEventListener("keydown", (e) => {
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, PageDown: at + SHOWN, PageUp: at - SHOWN }[e.key];
    if (to !== undefined && flat.length) { e.preventDefault(); at = Math.max(0, Math.min(flat.length - 1, to)); mark(); }
    if (e.key === "Enter" && flat[at]) { e.preventDefault(); choose(flat[at]); }
  });
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  draw();
  dialog.showModal(); // the browser keeps the focus inside, closes on Esc and gives the focus back
}

const isMac = /Mac|iPhone|iPad/.test(navigator.platform);
document.addEventListener("keydown", (e) => {
  if (e.key.toLowerCase() !== "k" || !(isMac ? e.metaKey : e.ctrlKey) || e.altKey || e.shiftKey) return;
  e.preventDefault();
  const open = document.querySelector("dialog.find[open]");
  if (open) open.close(); else openFind();
});
