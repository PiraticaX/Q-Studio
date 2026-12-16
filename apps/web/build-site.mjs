import { readFileSync, writeFileSync, mkdirSync, cpSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join, resolve } from "node:path";

const root = fileURLToPath(new URL(".", import.meta.url));
const preview = process.argv[2] === "--local-preview";
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url) &&
    process.argv.length !== (preview ? 5 : 2)) {
  throw new Error("Usage: build-site.mjs [--local-preview manifest.json output-directory]");
}
const input = preview ? resolve(process.argv[3]) : join(root, "releases.json");
const out = preview ? resolve(process.argv[4]) : join(root, "dist", "desktop-site");
if (preview && (out === join(root, "dist") || out.startsWith(`${join(root, "dist")}/`) ||
    out.startsWith(`${join(root, "dist")}\\`))) {
  throw new Error("Use a separate output directory for local preview");
}
const manifest = JSON.parse(readFileSync(input, "utf8"));
const escape = value => String(value).replace(/[&<>"']/g, c =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const links = [["/download","Downloads"], ["/docs","Documentation"], ["/releases","Release notes"],
  ["/support","Support"], ["/privacy","Privacy"]];
const nav = links.map(([url,label])=>`<a href="${url}">${label}</a>`).join("");
const platforms = manifest.platforms.map(platform => {
  const title = escape(platform.name);
  const arch = escape(platform.architecture);
  if (platform.status !== "released")
    return `<article><h2>${title}</h2><p>${arch}</p><span class="badge">Release pending</span></article>`;
  const url = new URL(platform.url, preview ? "http://127.0.0.1" : undefined);
  const localInstaller = preview && /^[A-Za-z0-9._-]+\.(dmg|exe)$/.test(platform.filename) &&
    platform.url === `/installers/${platform.filename}`;
  if ((!localInstaller && (preview || url.protocol !== "https:")) || url.username || url.password || !manifest.version ||
      !url.pathname.includes(manifest.version) || !/^[a-f0-9]{64}$/.test(platform.sha256) ||
      decodeURIComponent(url.pathname.split("/").at(-1)) !== platform.filename ||
      !platform.minimumOS || !manifest.date || !Number.isSafeInteger(platform.bytes) ||
      platform.bytes <= 0 || (!preview && (platform.signed !== true || platform.verified !== true ||
      (platform.name === "macOS" && platform.notarized !== true)))) {
    throw new Error("Installer has not met release gates");
  }
  return `<article><h2>${title}</h2><p>${arch} · ${escape(platform.minimumOS)}</p>
    <p>${escape(platform.filename)} · ${platform.bytes.toLocaleString("en")} bytes</p>
    <a class="button primary" href="${escape(preview ? url.pathname : url.href)}">Download for ${title}</a>
    <p>SHA-256 <code>${platform.sha256}</code></p><a href="/releases">Release notes</a></article>`;
}).join("");
const pages = {
  "/": ["Q-Studio by QIRIS", `<section class="hero"><p class="eyebrow">Q-Studio Desktop</p>
    <h1>Design quantum circuits. Run simulations. Explore the results.</h1>
    <p>Build and inspect reproducible quantum experiments with Q-Studio by QIRIS.</p>
    <div class="actions"><a class="button primary" href="/download">Mac &amp; Windows downloads</a>
    <a class="button" href="/app">Open Web Studio</a></div></section>
    <section><h2>From circuit to result</h2><ol><li>Place a Hadamard gate and a controlled X gate.</li>
    <li>Run the bundled simulator with a recorded seed.</li><li>Inspect the measurement outcomes and export the result.</li></ol>
    <p>The desktop edition is designed for offline local experiments without an account. Web Studio remains available.</p>
    <a href="/docs/desktop">Desktop quick start</a></section>`],
  "/download": ["Downloads", `<h1>Download Q-Studio</h1>${preview ? "<p>Internal preview. Installer signing and platform qualification are pending.</p>" : ""}<div class="cards">${platforms}</div>
    <p><a href="/docs/desktop">Installation and verification</a> · <a href="/app">Open Web Studio</a></p>`],
  "/docs": ["Documentation", `<h1>Q-Studio documentation</h1><div class="cards"><article><h2>Desktop</h2>
    <a href="/docs/desktop">Installation, first experiment and local data</a></article>
    <article><h2>Web Studio</h2><a href="/docs/getting-started">Hosted workspace documentation</a></article></div>`],
  "/docs/desktop": ["Desktop quick start", `<h1>Desktop quick start</h1><h2>Install</h2><p>Use the signed installer for your architecture once it is marked available. Compare its SHA-256 with the download page using <code>shasum -a 256</code> on macOS or <code>Get-FileHash -Algorithm SHA256</code> on Windows.</p>
    <h2>Run a first experiment</h2><p>Open a local project, choose the Bell example in Algorithms, run the bundled simulator and open the completed result. Review the seed and circuit metadata before exporting your results.</p>
    <h2>Back up your work</h2><p>Use Show data folder in Desktop settings. Quit Q-Studio before copying its research folder. Keep the original until you verify a restore.</p>
    <h2>Move from Web Studio</h2><p>Keep the original hosted project. Test a project export and import before relying on a migration. Treat historical results, team permissions and provider credentials as separate records.</p>`],
  "/releases": ["Release notes", `<h1>Release notes</h1>${manifest.version ?
    `<h2>${escape(manifest.version)}</h2><p>${escape(manifest.date)} · ${escape(manifest.channel)}</p><p>${escape(manifest.notes || "")}</p>` :
    "<p>No public desktop release yet. Platform downloads will appear after installer qualification.</p>"}<a href="/download">Download centre</a>`],
  "/support": ["Support", `<h1>Q-Studio support</h1><p>For installation, offline simulation or data recovery help, email
    <a href="mailto:info@qiris.in">info@qiris.in</a>.</p><p>Include your OS, CPU architecture, Q-Studio version, steps to reproduce and the visible error. Remove credentials, private project details and file paths before sharing logs.</p>
    <p>Keep the original research folder if a launch or update fails.</p><a href="/docs/desktop">Desktop help</a>`],
  "/privacy/desktop": ["Desktop privacy", `<h1>Desktop privacy</h1><p>Local workspace, simulation, research files and Copilot model files are stored on your computer. Downloading the installer and using online integrations require a connection.</p>
    <h2>Optional usage statistics</h2><p>Tracking starts off. If enabled and a collector is configured, Q-Studio can report a random installation identifier, platform, app version and UTC day. Turn tracking off or reset the identifier in Desktop settings. Installation counts do not measure unique people.</p>
    <p>Contact <a href="mailto:info@qiris.in">info@qiris.in</a> with privacy questions.</p><a href="/privacy">Hosted edition privacy policy</a>`],
};

for (const [url,[title,body]] of Object.entries(pages)) {
  const folder = join(out, url.slice(1));
  mkdirSync(folder,{recursive:true});
  writeFileSync(join(folder,"index.html"),`<!doctype html><html lang="en"><meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1"><title>${escape(title)} · Q-Studio</title>
  <link rel="stylesheet" href="/desktop-site.css"><body>
  <header><a class="mark" href="/"><img src="/desktop-brand.png" width="32" height="32" alt="">Q-Studio <small>by QIRIS</small></a>
  <nav aria-label="Primary">${nav}</nav><a class="button" href="/app">Open Web Studio</a></header>
  <main>${body}</main><footer><strong>QIRIS Private Limited</strong><nav aria-label="Footer">${nav}
  <a href="/privacy/desktop">Desktop privacy</a><a href="mailto:info@qiris.in">info@qiris.in</a></nav></footer></body></html>`);
}
cpSync(join(root,"../../brand/qiris-mark-64.png"),join(out,"desktop-brand.png"));
cpSync(join(root,"desktop-site.css"),join(out,"desktop-site.css"));
if (!preview) cpSync(input,join(out,"desktop-releases.json"));
