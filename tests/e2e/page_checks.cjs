// Browser check of the Page step on the fictional demo shop. Needs two local servers:
//   python3 bench/demo_before_after.py --serve before          (shop on :8767)
//   python3 -m sitedoctor serve 8768 --allow-private           (SiteDoctor on :8768)
//   PLAYWRIGHT=/path/to/node_modules/playwright node tests/e2e/page_checks.cjs [screenshot-dir]
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const BASE = process.env.BASE || "http://127.0.0.1:8768";
const SHOP = process.env.SHOP || "http://127.0.0.1:8767/";
const OUT = process.argv[2];
const assert = (ok, msg) => { if (!ok) throw new Error("FAILED: " + msg); console.log("ok  " + msg); };

(async () => {
  const browser = await chromium.launch();
  const errors = [];
  for (const [name, viewport] of [["desktop", { width: 1280, height: 900 }], ["mobile", { width: 390, height: 844 }]]) {
    const page = await browser.newPage({ viewport });
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(BASE + "/");
    await page.fill("#u", SHOP);
    await page.click("#go");
    await page.waitForFunction(() => !document.getElementById("go").disabled, null, { timeout: 30000 });
    const verdict = await page.textContent("#verdict");
    assert(verdict.includes("has a problem at Page"), `${name}: verdict names the Page step`);
    const state = await page.$eval('[data-id="page"]', (li) => li.dataset.s);
    assert(state === "fail", `${name}: Page step is FAIL (password over plain HTTP)`);
    const panel = await page.textContent("#panel");
    for (const text of ["passwords travel unencrypted", "no <title>", "robots meta says noindex",
                        "3 image(s) without alt text", "a placeholder is not a label", "/old-offer (404)"]) {
      assert(panel.includes(text), `${name}: panel shows "${text}"`);
    }
    const injected = await page.$$eval("#panel script, #panel img", (n) => n.length);
    assert(injected === 0, `${name}: no markup from the site is rendered in the panel`);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    assert(!overflow, `${name}: no horizontal scrolling at ${viewport.width}px`);
    if (OUT) {
      await page.screenshot({ path: `${OUT}/2026-12-19-${name}-page-checks.png`, fullPage: name === "mobile" });
      if (name === "desktop") {
        await page.$eval("#panel", (p) => p.scrollIntoView());
        await page.screenshot({ path: `${OUT}/2026-12-19-desktop-page-details.png` });
      }
    }
    await page.close();
  }
  assert(errors.length === 0, "no console errors: " + errors.join(" | "));
  await browser.close();
})().catch((e) => { console.error(e.message); process.exit(1); });
