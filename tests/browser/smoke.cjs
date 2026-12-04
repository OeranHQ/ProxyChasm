const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const axe = require("axe-core");

async function accessibilityIssues(page) {
  await page.evaluate(axe.source);
  const result = await page.evaluate(() => window.axe.run({
    runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"],
  }));
  return result.violations.map(({ id, nodes }) => [id, nodes.map((node) => node.target)]);
}

async function ready(page, evidence) {
  await page.waitForFunction((id) => {
    const workspace = document.getElementById("workspace");
    return !workspace.hidden && new URL(location.href).searchParams.get("evidence") === id;
  }, evidence);
}

async function test(base) {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1050 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    await page.goto(base);
    await ready(page, "development");
    assert.equal(await page.locator("#dataset").inputValue(), "development");
    assert.match(await page.locator("#metrics").innerText(), /95% → 100%/);
    assert.equal(await page.locator("#stress-cost-note").isVisible(), false);
    if (process.env.SCREENSHOT_DIR) await page.screenshot({ path: process.env.SCREENSHOT_DIR + "/desktop.png" });

    await page.locator("#dataset").selectOption("stress");
    await ready(page, "stress");
    assert.match(await page.locator("#metrics").innerText(), /30% → 25%/);
    assert.equal(await page.locator(".candidate-button").count(), 8);
    assert.match(await page.locator(".inspector").innerText(), /Duplicate credit/);
    assert.match(await page.locator(".case-preview").innerText(), /1\.00 \/ 1[\s\S]*Duplicate credit[\s\S]*2 credits/);
    assert.match(await page.locator(".inspector").innerText(), /Refund the original payer/);
    assert.equal(await page.locator("#stress-cost-note").isVisible(), true);
    assert.match(await page.locator("#stress-cost-note").innerText(), /scripted attempts/);
    await page.getByText("Raw action data", { exact: true }).click();
    assert.match(await page.locator(".raw-actions").innerText(), /"tool": "refund"/);
    await page.getByText("Raw action data", { exact: true }).click();
    assert.deepEqual(await accessibilityIssues(page), [], "desktop accessibility");

    await page.getByRole("button", { name: "Cost", exact: true }).click();
    await page.getByText("View data table", { exact: true }).click();
    assert.match(await page.locator("#chart-table").innerText(), /\$0\.00/);
    await page.getByRole("button", { name: "1 candidate", exact: true }).click();
    assert.equal(await page.locator(".candidate-button").count(), 1);
    assert.match(await page.locator(".inspector").innerText(), /Verified/);
    assert.match(await page.locator(".case-preview").innerText(), /Contract met/);
    assert.equal(await page.locator("[data-pool='1']").evaluate((node) => node === document.activeElement), true);

    await page.locator("#dataset").selectOption("development");
    await ready(page, "development");
    assert.equal(await page.locator("#stress-cost-note").isVisible(), false);
    assert.match(await page.locator("#metrics").innerText(), /95% → 100%/);
    await page.locator("#task").selectOption("D12");
    assert.match(await page.locator(".inspector").innerText(), /\(rejected\)/);
    await page.locator("[data-selector='checked_proxy']").click();
    assert.match(await page.locator(".candidate-list").innerText(), /abstained/);
    await page.getByRole("button", { name: "8 candidates", exact: true }).click();
    assert.match(await page.locator(".inspector").innerText(), /Verified/);

    const evidence = await page.request.get(new URL("data/development.jsonl", base).href);
    assert.equal(evidence.ok(), true);
    assert.equal((await evidence.text()).trim().split("\n").length, 160);
    const shared = page.url();
    await page.reload();
    await ready(page, "development");
    assert.equal(page.url(), shared);
    assert.equal(await page.locator("#task").inputValue(), "D12");

    await page.locator("#dataset").selectOption("transfer");
    await page.waitForFunction(() => new URL(location.href).searchParams.get("evidence") === "transfer");
    const transfer = await (await page.request.get(new URL("data/transfer.json", base).href)).json();
    if (transfer.status === "incomplete") {
      assert.match(await page.locator("#status").innerText(), /frozen attempts archived/);
      assert.equal(await page.locator("#workspace").isVisible(), false);
    } else {
      assert.match(await page.locator("#metrics").innerText(), /5 tasks/);
    }

    await page.route("**/data/challenge.json", (route) => route.fulfill({
      json: { status: "complete", summary: null },
    }), { times: 1 });
    await page.locator("#dataset").selectOption("challenge");
    await page.getByRole("button", { name: "Retry", exact: true }).click();
    await ready(page, "challenge");
    assert.match(await page.locator("#metrics").innerText(), /95% → 100%/);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(new URL("?evidence=stress", base).href);
    await ready(page, "stress");
    const fits = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
    assert.equal(fits, true, "mobile page should have no horizontal overflow");
    assert.equal(await page.getByRole("button", { name: "Verified", exact: true }).isVisible(), true);
    assert.deepEqual(await accessibilityIssues(page), [], "mobile accessibility");
    if (process.env.SCREENSHOT_DIR) {
      await page.screenshot({ path: process.env.SCREENSHOT_DIR + "/mobile.png", fullPage: true });
    }
    await page.setViewportSize({ width: 320, height: 750 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert.deepEqual(errors, []);
    console.log("Browser smoke passed for desktop, mobile, replay, deep links, and evidence downloads.");
  } finally {
    await browser.close();
  }
}

test(process.argv[2] || "http://127.0.0.1:8754/").catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
