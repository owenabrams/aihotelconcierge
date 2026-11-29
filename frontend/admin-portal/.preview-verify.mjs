// Untracked preview-verification script (Tasks 21 + 22). Drives a headless
// login through the public preview proxy, then dumps the rendered DOM for the
// packages and lodges screens to prove the new views render with live data.
import puppeteer from "puppeteer-core";

const PUBLIC = "https://5oxlkdhsublf.preview.us1.vorflux.com/admin/";
const CHROME = "/usr/bin/google-chrome-stable";

function stripNoise(html) {
  let t = (html.match(/<body.*?<\/body>/s) || ["", html])[1] ?? html;
  t = t.replace(/<script[\s\S]*?<\/script>/g, " ");
  t = t.replace(/<style[\s\S]*?<\/style>/g, " ");
  t = t.replace(/<svg[\s\S]*?<\/svg>/g, " ");
  // collapse tags but keep class + text for key elements
  return t;
}

function visibleText(html) {
  const t = stripNoise(html).replace(/<[^>]+>/g, " ");
  return t.replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
}

function countClass(html, cls) {
  const re = new RegExp(`class="[^"]*\\b${cls}\\b`, "g");
  return (html.match(re) || []).length;
}

const browser = await puppeteer.launch({
  executablePath: CHROME,
  headless: "new",
  args: ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
});

try {
  const page = await browser.newPage();
  await page.setViewport({ width: 1440, height: 900 });
  const apiCalls = [];
  page.on("response", (r) => {
    const u = r.url();
    if (u.includes("/api/admin/packages") || u.includes("/api/admin/lodges") || u.includes("/api/companies") || u.includes("/api/auth/")) {
      apiCalls.push(`${r.status()} ${u.replace(/^https:\/\/[^/]+/, "")}`);
    }
  });

  // 1. Load the public app (login screen).
  await page.goto(PUBLIC, { waitUntil: "networkidle2", timeout: 30000 });

  // 2. Fill the dev-mode login and submit.
  await page.type("#admin-email", "admin@example.com");
  await page.type("#admin-password", "anything");
  await page.click('button[type="submit"]');
  // Wait for the packages grid to render (PackageList fetches /api/admin/packages).
  await page.waitForSelector(".admin-card-grid, .admin-empty, .error-banner", { timeout: 20000 });
  await new Promise((r) => setTimeout(r, 1500));

  const packagesHtml = await page.content();
  const packageCards = countClass(packagesHtml, "admin-card");
  const pkgText = visibleText(packagesHtml);
  console.log("=== API CALLS ===");
  console.log(apiCalls.join("\n") || "(none)");
  console.log("\n=== PACKAGES SCREEN ===");
  console.log("package cards (.admin-card):", packageCards);
  console.log("has Add Package btn:", /btn-add-package/.test(packagesHtml));
  console.log("has tier chips:", countClass(packagesHtml, "tier-chip"));
  console.log("sample text:", pkgText.slice(0, 400));

  // 3. Navigate to Lodges via the sidebar nav button.
  const navLodge = await page.$('[data-component-id="nav-lodges"]');
  if (navLodge) {
    await navLodge.click();
    await page.waitForSelector(".lodge-grid, .admin-empty, .error-banner", { timeout: 20000 });
    await new Promise((r) => setTimeout(r, 1500));
    const lodgesHtml = await page.content();
    console.log("\n=== LODGES SCREEN ===");
    console.log("lodge cards (.lodge-card):", countClass(lodgesHtml, "lodge-card"));
    console.log("filter chips (.filter-chip):", countClass(lodgesHtml, "filter-chip"));
    console.log("has Add Lodge btn:", /btn-add-lodge/.test(lodgesHtml));
    console.log("capacity bars:", countClass(lodgesHtml, "capacity-bar"));
    console.log("sample text:", visibleText(lodgesHtml).slice(0, 400));
  } else {
    console.log("\n=== LODGES SCREEN ===\nnav-lodges button not found");
  }

  // 4. Open a package edit modal and check it renders the form sections.
  const navPackages = await page.$('[data-component-id="nav-packages"]');
  if (navPackages) await navPackages.click();
  await page.waitForSelector(".admin-card-grid", { timeout: 10000 });
  await new Promise((r) => setTimeout(r, 800));
  const pkgCard = await page.$('[data-component-id^="pkg-card-"]');
  if (pkgCard) {
    await pkgCard.click();
    await page.waitForSelector(".modal-content", { timeout: 10000 });
    await new Promise((r) => setTimeout(r, 1200));
    const editHtml = await page.content();
    console.log("\n=== PACKAGE EDIT MODAL ===");
    console.log("modal present:", /modal-content/.test(editHtml));
    console.log("name input:", /inp-pkg-name/.test(editHtml));
    console.log("tier select:", /inp-pkg-tier/.test(editHtml));
    console.log("month checkboxes:", countClass(editHtml, "month-checkbox"));
    console.log("lodge assign rows:", countClass(editHtml, "lodge-assign-row"));
    console.log("save btn:", /btn-pkg-save/.test(editHtml));
    console.log("danger zone:", /danger-zone/.test(editHtml));
  } else {
    console.log("\n=== PACKAGE EDIT MODAL ===\nno package card found");
  }
} catch (err) {
  console.error("VERIFY FAILED:", err.message);
  process.exitCode = 1;
} finally {
  await browser.close();
}
