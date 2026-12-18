// Takes an email/social preview image of every demo's home page.
// Output per demo: <slug>/preview.jpg (1200x630, top of the site as a customer would see it).
// The Ai Speaks preview bar, countdown and chat bubble are hidden so the picture shows only their site.
// Skips demos whose preview is newer than their index.html (run with --all to redo every one).
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const ROOT = process.cwd();
const BASE = process.env.SHOOT_BASE || "http://127.0.0.1:8080";
const force = process.argv.includes("--all");
const SKIP = ["engine", "niches", "tools", "tests", "onboarding", "node_modules"];
const HIDE = `.asx-bar,.asx-exp,[class*="chat"],[id*="chat"],.asx-text,.fab,.float-cta{display:none!important}`;

const slugs = fs.readdirSync(ROOT).filter((d) => {
  const idx = path.join(ROOT, d, "index.html");
  if (d.startsWith(".") || SKIP.includes(d) || !fs.existsSync(idx)) return false;
  const shot = path.join(ROOT, d, "preview.jpg");
  return force || !fs.existsSync(shot) || fs.statSync(shot).mtimeMs < fs.statSync(idx).mtimeMs;
});

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
let done = 0;
for (const slug of slugs) {
  try {
    await page.goto(`${BASE}/${slug}/?noping`, { waitUntil: "networkidle", timeout: 45000 });
    await page.addStyleTag({ content: HIDE });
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
