// The whole workflow in a real browser, at 1440x900 and 390x844: check, problems, paths, compare, report, and the
// states between them. Starts its own servers (serve.py); nothing leaves this computer.
//   PLAYWRIGHT=/path/to/node_modules/playwright PYTHON=.venv/bin/python node tests/e2e/workflow.cjs [picture-dir]
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const { spawn } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { createInterface } = require("node:readline");
const path = require("node:path");

const OUT = process.argv[2];
// ONLY=desktop or ONLY=phone runs one size, so that the two can run side by side
const SIZES = [["desktop", { width: 1440, height: 900 }], ["phone", { width: 390, height: 844 }]].filter(([size]) => !process.env.ONLY || size === process.env.ONLY);
let count = 0;
const ok = (yes, text) => { if (!yes) throw new Error("FAILED: " + text); count++; console.log("ok  " + text); };
const equal = (got, want, text) => ok(got === want, got === want ? text : `${text}: got ${JSON.stringify(got)}, expected ${JSON.stringify(want)}`);

(async () => {
  const python = spawn(process.env.PYTHON || "python3", [path.join(__dirname, "serve.py")], { stdio: ["pipe", "pipe", "inherit"] });
  const said = createInterface({ input: python.stdout })[Symbol.asyncIterator]();
  const at = JSON.parse((await said.next()).value);
  const browser = await chromium.launch();
  const errors = [], outside = [];

  async function open(size, viewport, base) {
    const context = await browser.newContext({ viewport, acceptDownloads: true });
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
    const page = await context.newPage();
    page.on("console", (m) => m.type() === "error" && errors.push(`${size} ${m.text()}`));
    page.on("pageerror", (e) => errors.push(`${size} ${e.message}`));
    page.on("request", (r) => /^(blob|data):/.test(r.url()) || r.url().startsWith(base + "/") || outside.push(r.url()));
    await page.goto(base + "/");
    const text = (sel) => page.textContent(sel);
    const title = async (want) => { // waits: a tab or a key press changes the screen a moment later
      await page.waitForFunction((t) => document.querySelector("#title").textContent === t, want, { timeout: 5000 }).catch(() => {});
      equal(await text("#title"), want, `${size}: the title is “${want}”`);
    };
    const ready = () => page.waitForFunction(() => !document.querySelector(".main.quiet"), null, { timeout: 40000 });
    return {
      page, text, title, ready, close: () => context.close(),
      go: async (address) => { await page.fill("#address", address); await page.press("#address", "Enter"); await ready(); },
      file: async (name, body) => {
        const [chooser] = await Promise.all([page.waitForEvent("filechooser"), page.click("#open")]);
        await chooser.setFiles({ name, mimeType: "application/json", buffer: Buffer.from(body) });
        await page.waitForTimeout(150);
      },
      clip: () => page.evaluate(() => navigator.clipboard.readText()),
      seen: async (name) => {
        await page.waitForTimeout(600); // the lines are drawn in 0.45 s
        const wide = await page.evaluate(() => Math.max(document.documentElement.scrollWidth - innerWidth, document.querySelector("#desk").scrollWidth - document.querySelector("#desk").clientWidth));
        ok(wide <= 0, `${size}: ${name} has no sideways scroll`);
        if (OUT) await page.screenshot({ path: path.join(OUT, `${size}-${name}.png`) });
      },
    };
  }

  for (const [size, viewport] of SIZES) {
    const is = (got, want, text) => equal(got, want, `${size}: ${text}`), yes = (v, text) => ok(v, `${size}: ${text}`);
    const w = await open(size, viewport, at.public), { page, text, title } = w;

    // 1 and 2: the sample, seven stages
    is(await page.locator(".route li").count(), 7, "seven stages before the check");
    await w.seen("1-start");
    await page.click("#sample");
    await title("17 problems");
    is(await text("#origin"), "Sample data", "the sample is marked as sample data");
    is(await page.locator('.route li[data-state="ok"]').count(), 5, "five stages are in order");
    await w.seen("2-checked");
    const shop = (await text("#crumb")).split(",")[0];

    // 3: the table and the keyboard
    await page.click("#main");
    await title("Problems");
    const chosen = () => page.getAttribute('tr[aria-selected="true"]', "data-key");
    is(await page.locator("tr[data-key]").count(), 17, "17 rows");
    is(await chosen(), "hsts", "the first row is selected");
    yes((await text('tr[data-key="framing"]')).includes("same change as 02"), "a row says which change repairs it too");
    await page.keyboard.press("ArrowDown");
    is(await chosen(), "csp", "arrow down selects the next problem");
    const detail = size === "phone" ? "tr.more" : "#detail";
    yes((await text(detail)).includes("Content-Security-Policy: not sent"), "the selected problem shows its evidence");
    await w.seen("3-problems");
    await page.keyboard.press("End");
    is(await chosen(), "links", "End selects the last problem");
    await page.keyboard.press("/");
    await page.keyboard.type("croissant");
    is(await page.locator("tr[data-key]").count(), 1, "the filter finds one problem by its evidence");
    await page.fill("#filter", "nothing like this");
    yes(await page.isDisabled("#main"), "no match: the main button is off");
    await page.click("tr.none button");
    await page.click("#seg-fail");
    is(await page.locator("tr[data-key]").count(), 1, "one failure");
    await page.click("#seg-all");
    await page.selectOption("#stage", "Page");
    is(await page.locator("tr[data-key]").count(), 11, "eleven problems at stage Page");
    await page.selectOption("#stage", "");

    // 4: what to change, copy, test a path
    await page.click('tr[data-key="hsts"]');
    await page.locator("tr[aria-selected=true]").focus();
    await page.keyboard.press("Enter");
    await title("Browsers may still try plain HTTP");
    await page.click("#main");
    is(await w.clip(), 'add_header Strict-Transport-Security "max-age=31536000" always;', "copies the nginx line");
    await page.click("#for-Apache");
    await page.click("#main");
    is(await w.clip(), 'Header always set Strict-Transport-Security "max-age=31536000"', "copies the Apache line");
    await w.seen("4-header");
    await page.keyboard.press("ArrowLeft");
    await title("Broken link"); // from the first problem back to the last one
    is(await text(".now .big"), "404", "the broken link answers 404");
    is(await page.inputValue("#path"), "/offer", "the most similar working link is proposed");
    is(await page.getAttribute(".after", "data-state"), "proposed", "the proposal is not shown as tested");
    await w.seen("5-link");
    await page.fill("#path", "/nothing-here");
    await page.press("#path", "Enter");
    await page.waitForSelector('.after[data-state="bad"]');
    is(await text(".after .big"), "404", "a wrong proposal is really requested and fails");
    await page.fill("#path", "//example.com/");
    await page.press("#path", "Enter");
    await page.waitForFunction(() => /same site|one slash|start/i.test(document.querySelector(".after p").textContent));
    is(await page.getAttribute(".after", "data-state"), "bad", "an address on another site is refused");
    await page.click("#seg-list");
    await page.click('tr:has-text("/offer") button:has-text("Propose this")');
    await page.click("#main");
    await page.waitForSelector('.after[data-state="ok"]');
    is(await text(".after .big"), "200 OK", "the proposed path is really requested and works");
    await w.seen("6-tested");
    await page.click("#main");
    is(await w.clip(), '<a href="/offer">Christmas offer</a>', "copies the new link");
    await page.click("#seg-list");
    await w.seen("7-list");
    await page.keyboard.press("Escape");
    await title("Problems");

    // 5: check again and compare
    await page.click('#tabs a:has-text("Compare")');
    await title("Compare two runs");
    await w.seen("8-before");
    await page.click("#main");
    await page.waitForSelector(".sums");
    is(await text(".sums"), "16Fixed0New1Still open", "16 fixed, 0 new, 1 still open");
    await w.seen("9-compared");
    await page.click("#seg-open");
    yes((await text(".compare tbody")).includes("/img/croissant.png"), "what is still open is shown with its evidence");
    await page.reload();
    is(await text(".sums"), "16Fixed0New1Still open", "a reload keeps the result");

    // 6: report, three files, print
    await page.click("#main");
    await title("Report");
    await w.seen("10-report");
    const files = {};
    for (const kind of ["md", "json", "csv"]) {
      await page.click(`#as-${kind}`);
      const [download] = await Promise.all([page.waitForEvent("download"), page.click("#main")]);
      yes(download.suggestedFilename().endsWith("." + kind), `saves ${download.suggestedFilename().replace(/\d+/g, "0")}`);
      files[kind] = readFileSync(await download.path(), "utf8");
    }
    yes(files.md.includes("**Fixed: 16**") && files.md.includes("Sample data: Demo Bakery"), "Markdown has the comparison and the sample note");
    is(JSON.parse(files.json).changes.open[0].key, "access.img_alt", "JSON has the open problem");
    is(files.csv.split("\r\n").filter(Boolean).length, 2, "CSV has a header and one problem");
    await page.emulateMedia({ media: "print" });
    yes(await page.isVisible(".paper") && !(await page.isVisible("#bar")) && !(await page.isVisible(".top")), "print shows only the sheet");
    await page.emulateMedia({ media: "screen" });

    // what a person types is refused when it is private, also the address of the sample
    await page.click('#tabs a:has-text("Check")');
    await title("1 problem");
    for (const [address, name] of [["192.168.1.1", "private"], [`https://${shop}/`, "sample-typed"]]) {
      await w.go(address);
      await title("The way ends at Connection");
      yes((await text(".route")).includes("Refused: private address"), `${address.replace(/\d{4,}/, "PORT")} is refused and the page says why`);
      if (name === "private") await w.seen("state-private");
    }
    is(await text("#origin"), "", "a typed address is not marked as sample data");
    await w.go("no-such-site.invalid");
    await title("The way ends at Name");
    await w.seen("state-name");
    await w.go("ftp://example.com");
    await title("This address was not checked");
    await w.seen("state-input");

    // saved reports
    await w.file("clean.json", at.clean);
    await title("No problems found");
    yes(await page.locator(".clean li").count() >= 3, "it says what was not checked");
    await w.seen("state-clean");
    await page.click('#tabs a:has-text("Check")');
    await title("No problems found by these checks");
    await w.file("other.json", '{"a": 1}');
    await title("This file cannot be opened");
    await w.seen("state-file");
    await w.file("changed.json", files.json.replace("/img/croissant.png", "<img src=x onerror=document.title=3>"));
    await title("Problems");
    is(await page.locator("#desk img, #desk script").count(), 0, "markup in a report file stays text");
    yes((await text(size === "phone" ? "tr.more" : "#detail")).includes("<img src=x"), "and is shown as text");
    // a link can open the sample, and only the sample
    await page.goto("about:blank");
    await page.goto(at.public + "/#sample");
    await title("17 problems");
    is(new URL(page.url()).hash, "", "the mark leaves the address, so a reload does not run the sample again");
    await w.close();

    // a site with faults on this computer: only SiteDoctor started with --allow-private may contact it
    const l = await open(size, viewport, at.local);
    await l.go(at.site + "/seating");
    await l.page.evaluate(() => { location.hash = "#paths/links"; });
    await l.page.waitForSelector("#item-next");
    await l.title("3 broken links");
    is(await l.page.inputValue("#path"), "/products/alto-chair", "a proposal for the first one");
    await l.page.click("#item-next");
    is(await l.text(".after .big"), "NO PROPOSAL", "no invented proposal for the second one");
    await l.seen("state-no-proposal");
    await l.page.click('#tabs a:has-text("Check")');
    await l.go(at.site + "/hostile-page");
    for (const view of ["problems", "paths/links", "report"]) {
      await l.page.evaluate((v) => { location.hash = "#" + v; }, view);
      await l.page.waitForTimeout(80);
      is(await l.page.locator("#desk img, #desk script").count(), 0, `markup from a site stays text in ${view}`);
    }
    await l.page.click('#tabs a:has-text("Check")');
    await l.go(at.nobody);
    yes((await l.text(".route")).includes("Refused by the server"), "nobody listens at the address");
    await l.page.fill("#address", at.slow + "/seating");
    await l.page.press("#address", "Enter");
    await l.page.waitForSelector('.route li[data-state="ok"]:nth-child(2)');
    await l.seen("state-running");
    await l.page.click("#main");
    await l.ready();
    await l.title("Check cancelled");
    await l.seen("state-cancelled");
    if (size === "desktop") {
      await l.go(at.site + "/drip-headers");
      await l.page.click("#main");
      await l.title("The page does not arrive in time");
      is(await l.text(".now .big"), "TIMEOUT", "an answer that never ends is a timeout");
      await l.seen("state-timeout");
    }
    await l.close();
  }

  // the whole site and the search field, in both sizes
  for (const [size, viewport] of SIZES) {
    const is = (got, want, text) => equal(got, want, `${size}: ${text}`), yes = (v, text) => ok(v, `${size}: ${text}`);
    const w = await open(size, viewport, at.public), { page, text, title } = w;
    const save = async (id) => { await page.click("#as-" + id); const [d] = await Promise.all([page.waitForEvent("download"), page.click("#main")]); return [d.suggestedFilename(), readFileSync(await d.path(), "utf8")]; };
    await page.click("#sample");
    await title("17 problems");
    await page.click('#tabs a[href="#site"]');
    await title("The whole site");
    await w.seen("site-1-plan");
    await page.click("#main");
    await title("14 pages, 8 with problems");
    is(await page.locator(".groups button[id^=group-site], .groups button[id^=group-]:not(#group-all)").count(), 20, "twenty problems of the site");
    is(await page.locator("#rows tr[data-key]").count(), 3, "three broken links");
    const detail = size === "phone" ? ".more" : "#detail";
    yes((await text(detail)).includes("Closest page: /offer") && (await text(detail)).includes("“Christmas offer”"), "the broken link names the closest page and the words people click");
    await w.seen("site-2-broken");
    await page.click("#group-all");
    is(await page.locator("#rows tr[data-key]").count(), 14, "every page is in the table");
    await page.click('.steps button[aria-label="/news, failure"]');
    is(await page.getAttribute("#rows tr[aria-selected=true]", "data-key").then((u) => new URL(u).pathname), "/news", "a tile leads to its address");
    await page.keyboard.press("Escape");
    await page.click("#group-site\\.title_same");
    await page.locator("#rows tr").first().click();
    await page.keyboard.press("ArrowDown");
    yes((await text("#bar .lead b")) === "Place 2 of 4", "the arrow keys move through the places");
    await page.fill("#filter", "croissant");
    is(await page.locator("#rows tr[data-key]").count(), 1, "the filter keeps what fits");
    await page.fill("#filter", "");

    // the search field: by key and by button, a thing at its place, an action, Esc
    await page.keyboard.press("Escape");
    await page.click("#find");
    await page.keyboard.type("SOURDOUGH");
    is(await text('#found [aria-selected="true"] span'), "/bread/sourdough", "the search finds a page");
    await w.seen("find-1");
    await page.keyboard.press("Enter");
    is(await page.locator("dialog").count(), 0, "choosing closes the field");
    is(await page.getAttribute("#rows tr[aria-selected=true]", "data-key").then((u) => new URL(u).pathname), "/bread/sourdough", "and opens the page in the table");
    await page.focus("#filter");
    await page.keyboard.press(process.platform === "darwin" ? "Meta+k" : "Control+k");
    await page.keyboard.type("zzzz");
    yes((await text("#found")).includes("Nothing fits"), "a search without a result says so");
    await page.keyboard.press("Escape");
    is(await page.evaluate(() => document.activeElement.id), "filter", "Esc gives the focus back");
    await page.keyboard.press(process.platform === "darwin" ? "Meta+k" : "Control+k");
    await page.keyboard.type("repaired shop");
    await page.keyboard.press("Enter");
    await title("16 pages, 2 with problems");
    yes((await text(".groups")).includes("was 2") && (await text(".fixed")).includes("Broken links"), "the second reading says what was repaired");
    await w.seen("site-3-repaired");

    // the report about the site and its files
    await page.click("#main");
    yes((await text(".paper")).includes("16 pages read, 14 without"), "the paper is about the site");
    const [md, mdText] = await save("md"), [csv, csvText] = await save("csv"), [, pagesText] = await save("pages"), [xml, xmlText] = await save("xml"), [json, jsonText] = await save("json");
    yes(md.endsWith("-site.md") && mdText.includes("Fixed: Broken links") && csv.endsWith("-site.csv") && csvText.startsWith("\ufeff") && pagesText.split("\n").length >= 17, "Markdown and both tables are saved");
    yes(xml === "sitemap.xml" && xmlText.split("<loc>").length === 17, "a sitemap of sixteen pages is saved");
    await w.seen("site-4-report");
    await page.click("#seg-page");
    yes((await text(".paper")).includes("17 problems"), "the report of the one page is still there");

    // one page of the site alone, and the saved record opened again
    await page.click('#tabs a[href="#site"]');
    await page.locator(size === "phone" ? ".more #alone" : "#detail #alone").click();
    await w.ready();
    await title("1 problem");
    await w.close();
    const again = await open(size, viewport, at.public);
    await again.file(json, jsonText);
    await again.title("16 pages, 2 with problems");
    await again.page.reload();
    await again.title("16 pages, 2 with problems");
    await again.page.click('#tabs a[href="#report"]');
    await again.title("Report");
    // a site whose address carries a quotation mark: the text to paste must not get a new attribute
    const evil = JSON.parse(jsonText), base = evil.target.replace(/\/$/, ""), bad = base + '/offr"x="y', from = [{ url: evil.target, text: "Offer", tag: "a" }];
    const renamed = JSON.parse(JSON.stringify(evil).replaceAll(base + '/offer"', base + '/offer\\"x=\\"y"'));
    renamed.others.push({ ...renamed.others[0], url: bad, kind: "file", type: "text/html", status: 404, via: "link", depth: 1 });
    renamed.into[bad] = { total: 1, from };
    await again.page.click('#tabs a[href="#check"]');
    await again.file("evil.json", JSON.stringify(renamed));
    await again.page.click("#group-site\\.broken");
    if (size === "phone") await again.page.locator("#rows tr").first().click();
    const pasted = await again.page.locator(`${detail} pre.raw`).last().innerText();
    yes(pasted === 'href="/offer&quot;x=&quot;y"', "a quotation mark in an address stays inside the link to paste: " + pasted);
    await again.close();
  }

  const w = await open("desktop", SIZES[0][1], at.public);
  python.stdin.write("stop\n");
  await said.next();
  await w.page.click("#sample");
  await w.ready();
  ok((await w.text("[role=alert]")).includes("SiteDoctor itself does not answer"), "SiteDoctor was stopped: the page says so");
  // the browser itself notes the four requests refused on purpose above, two in each size, and the stopped server
  const own = errors.filter((e) => /status of 400/.test(e)).length, rest = errors.filter((e) => !/status of 400|ERR_CONNECTION_REFUSED/.test(e));
  equal(`${own} ${rest.join(" | ")}`, `${2 * SIZES.length} `, "no other errors in the console");
  equal(outside.join(" | "), "", "no request to any other address");
  console.log(`${count} checks passed`);
  await browser.close();
  python.stdin.end();
})().catch((e) => { console.error(e.message); process.exit(1); });
