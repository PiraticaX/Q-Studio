import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { createReadStream } from "node:fs";
import { mkdtemp, readFile, rm, stat, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { basename, join, resolve } from "node:path";
import { spawnSync } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const root = fileURLToPath(new URL(".", import.meta.url));
const digest = async stream => {
  const hash = createHash("sha256");
  for await (const chunk of stream) hash.update(chunk);
  return hash.digest("hex");
};
const build = (...args) => spawnSync(process.execPath, [join(root, "build-site.mjs"), ...args], { encoding: "utf8" });

test("download page serves and verifies both installer files", async () => {
  const version = process.env.QSTUDIO_TEST_VERSION || "1.1.0";
  const files = [process.env.QSTUDIO_TEST_DMG, process.env.QSTUDIO_TEST_EXE];
  assert.ok(files.every(Boolean), "Set QSTUDIO_TEST_DMG and QSTUDIO_TEST_EXE to the built installers");
  const temp = await mkdtemp(join(tmpdir(), "qstudio-site-"));
  const out = join(temp, "site");
  let server, browser;
  try {
    const installers = new Map();
    const platforms = await Promise.all(files.map(async (path, index) => {
      path = resolve(path);
      const filename = basename(path);
      const url = "/installers/" + filename;
      const bytes = (await stat(path)).size;
      installers.set(url, { path, bytes, filename });
      return {
        name: index ? "Windows" : "macOS", architecture: index ? "x64" : "Apple Silicon",
        minimumOS: index ? "Windows 10 or later" : "macOS 13 or later",
        status: "released", url, filename, bytes, sha256: await digest(createReadStream(path)),
      };
    }));
    const manifest = join(temp, "preview.json");
    await writeFile(manifest, JSON.stringify({ version, date: "Internal", channel: "Preview", platforms }));
    const generated = build("--local-preview", manifest, out);
    assert.equal(generated.status, 0, generated.stderr);
    const blocked = build("--local-preview", manifest, join(root, "dist", "desktop-site"));
    assert.equal(blocked.status, 1, "Preview must not overwrite the public build");

    server = createServer(async (request, response) => {
      const pathname = new URL(request.url, "http://127.0.0.1").pathname;
      const installer = installers.get(pathname);
      if (installer) {
        response.writeHead(200, {
          "Content-Type": "application/octet-stream",
          "Content-Length": installer.bytes,
          "Content-Disposition": `attachment; filename="${installer.filename}"`,
        });
        return createReadStream(installer.path).pipe(response);
      }
      const pages = new Set(["/", "/download", "/docs", "/docs/desktop", "/releases", "/support", "/privacy/desktop"]);
      const assets = new Map([["/desktop-site.css", "text/css"], ["/desktop-brand.png", "image/png"]]);
      const file = pages.has(pathname) ? join(out, pathname, "index.html")
        : assets.has(pathname) ? join(out, pathname) : null;
      if (!file) return response.writeHead(404).end();
      response.writeHead(200, {"Content-Type": assets.get(pathname) || "text/html"});
      response.end(await readFile(file));
    });
    await new Promise((done, fail) => { server.once("error", fail); server.listen(0, "127.0.0.1", done); });
    browser = await chromium.launch();
    const page = await browser.newPage({ acceptDownloads: true });
    const origin = `http://127.0.0.1:${server.address().port}`;
    assert.equal((await page.goto(origin)).status(), 200);
    assert.equal(await page.getByRole("link", {name: "Open Web Studio"}).first().getAttribute("href"), "/app");
    await page.getByRole("link", {name: "Mac & Windows downloads"}).click();
    await page.getByRole("heading", {name: "Download Q-Studio"}).waitFor();
    for (const platform of platforms) {
      const card = page.locator("article").filter({has: page.getByRole("heading", {name: platform.name, exact: true})});
      assert.equal(await card.locator("code").textContent(), platform.sha256);
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        card.getByRole("link", {name: `Download for ${platform.name}`}).click(),
      ]);
      const path = await download.path();
      assert.equal(download.suggestedFilename(), platform.filename);
      assert.equal((await stat(path)).size, platform.bytes);
      assert.equal(await digest(createReadStream(path)), platform.sha256);
      await download.delete();
    }
    for (const path of ["/docs", "/docs/desktop", "/releases", "/support", "/privacy/desktop"]) {
      assert.equal((await page.goto(origin + path)).status(), 200);
      assert.equal(await page.locator("main h1").count(), 1);
    }
    const publicManifest = JSON.parse(await readFile(join(root, "dist", "desktop-site", "desktop-releases.json"), "utf8"));
    assert.ok(publicManifest.platforms.every(platform => platform.status === "pending"));
    const publicPage = await readFile(join(root, "dist", "desktop-site", "download", "index.html"), "utf8");
    assert.equal([...publicPage.matchAll(/Release pending/g)].length, 2);
    assert.ok(!publicPage.includes("/installers/"));
  } finally {
    if (browser) await browser.close();
    if (server?.listening) await new Promise(done => server.close(done));
    await rm(temp, { recursive: true, force: true });
  }
});
