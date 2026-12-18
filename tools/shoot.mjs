// Takes an email/social preview image of every demo's home page.
// Output per demo: <slug>/preview.jpg (1200x630, top of the page as a visitor sees it).
// Skips demos whose preview is newer than their index.html.
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const ROOT = process.cwd();
const BASE = process.env.SHOOT_BASE || "http://127.0.0.1:8080";
const force = process.argv.includes("--all");

const slugs = fs.readdirSync(ROOT).filter((d) => {
  const idx = path.join(ROOT, d, "index.html");
  if (!fs.existsSync(idx) || d.startsWith(".") || ["engine", "niches", "tools", "tests", "onboarding"].includes(d)) return false;
  const shot = path.join(ROOT, d, "preview.jpg");
  return force || !fs.existsSync(shot) || fs.statSync(shot).mtimeMs < fs.statSync(idx).mtimeMs;
});

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
let done = 0;
for (const slug of slugs) {
  try {
    await page.goto(`${BASE}/${slug}/?noping`, { waitUntil: "networkidle", timeout: 45000 });
    await page.waitForTimeout(1200);
    await page.screenshot({ path: path.join(ROOT, slug, "preview.jpg"), type: "jpeg", quality: 82 });
    done++;
    console.log("shot", slug);
  } catch (e) {
    console.log("FAILED", slug, e.message);
    process.exitCode = 1;
  }
}
await browser.close();
console.log(`${done}/${slugs.length} previews written`);
