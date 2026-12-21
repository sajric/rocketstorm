const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const test = require("node:test");

test("Launch Lab challenges, weather, translations and mobile layout", async () => {
  const browser = await chromium.launch({ channel: "msedge" });
  try {
    const page = await browser.newPage({ reducedMotion: "reduce" });
    page.setDefaultTimeout(16000);
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto("http://localhost:8081", { waitUntil: "domcontentloaded" });
    await page.waitForSelector("#dashboard");
    assert(await page.isHidden("#adminDesk"));
    assert(await page.isHidden("#loginForm"));
    await page.click("#access");
    assert(await page.isVisible("#loginForm"));
    await page.click("#access");
    await page.click("#labButton");
    const ship = index => page.locator("#fleet button").nth(index).click();
    async function fly(stars, complete = false) {
      await page.click("#labLaunch");
      await page.waitForSelector("#victory[open]");
      assert((await page.innerText("#tally")).includes(stars + "/3"));
      assert.equal(await page.isVisible("#graduation"), complete);
      await page.click("#victory button");
    }

    await page.waitForSelector("#labLaunch:enabled");
    await page.check("#labStorm");
    assert(await page.isDisabled("#labLaunch"));
    await page.uncheck("#labStorm");
    await page.fill("#labWind", "31");
    assert(await page.isDisabled("#labLaunch"));
    await page.fill("#labWind", "30");
    await ship(3);
    await page.fill("#fuel", "100");
    for (const id of ["earth", "lunar", "mars"]) {
      await page.click("#" + id);
      assert.equal(await page.inputValue("#mass"), "50");
      await fly(0);
    }
    const challenges = [
      ["earth", 0, 0, 50, 53, 60, 1],
      ["lunar", 2, 3, 12000, 80, 84, 2],
      ["mars", 1, 2, 1500, 88, 90, 3]
    ];
    for (const [id, model, cargo, kg, min, max, stars] of challenges) {
      await page.click("#" + id);
      await ship(model);
      await page.selectOption("#cargo", String(cargo));
      await page.fill("#mass", String(kg));
      for (const [fuel, count] of [[min-1, 4], [max+1, 4], [max, 5], [min, 5]]) {
        await page.fill("#fuel", String(fuel));
        assert.equal(await page.locator("#objectives .met").count(), count);
      }
      await fly(stars, stars === 3);
    }
    await fly(3);
    await page.setViewportSize({ width: 375, height: 800 });
    for (const lang of ["bs", "en", "it", "ca", "es"]) {
      await page.click("#languageButton");
      await page.click('[data-lang="' + lang + '"]');
      assert.equal(await page.evaluate(() => document.documentElement.lang), lang);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);
      await page.click('.helpRow [data-guide="1"]');
      assert((await page.innerText("#explain")).includes("500"));
      await page.keyboard.press("Escape");
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test("Guest wind chart distinguishes zero, missing hours and gaps between months", async () => {
  const browser = await chromium.launch({ channel: "msedge" });
  try {
    const page = await browser.newPage({ viewport: { width: 375, height: 800 } });
    await page.route("**/public/analytics/trends*", route => route.fulfill({
      headers: { "Access-Control-Allow-Origin": "*" },
      json: { items: [
        {month:"2026-01", launches:5, wind:"0.0", missing_wind:0},
        {month:"2026-02", launches:14, wind:"9.6", missing_wind:13},
        {month:"2026-03", launches:3, wind:null, missing_wind:3},
        {month:"2026-04", launches:1, wind:"7.2", missing_wind:0},
        {month:"2026-06", launches:2, wind:"4.0", missing_wind:0}
      ] }
    }));
    await page.goto("http://localhost:8081", { waitUntil: "domcontentloaded" });
    const targets = page.locator("#trends [tabindex]");
    await targets.first().focus();
    assert.match(await page.innerText("#trends output"), /0 km\/h/);
    await targets.nth(1).click();
    assert.match(await page.innerText("#trends output"), /9.6 km\/h.*1\/14/);
    await targets.nth(2).focus();
    assert.match(await page.innerText("#trends output"), /—.*0\/3/);
    assert.equal(await page.locator("#trends line").count(), 1);
    assert.equal(await page.locator("#trends circle").count(), 4);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);
  } finally {
    await browser.close();
  }
});
