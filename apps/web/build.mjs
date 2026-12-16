// Production/development bundle for the Q-Studio web app.
//   node build.mjs           → dist/ (minified, hashed assets)
//   node build.mjs --watch   → rebuilds on change
import * as esbuild from "esbuild";
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const dist = resolve(here, "dist");
const watch = process.argv.includes("--watch");
// Use local node_modules when installed (npm ci); otherwise fall back to NODE_PATH (pre-provisioned toolchains).
const nodePaths = existsSync(resolve(here, "node_modules")) ? [] : (process.env.NODE_PATH || "").split(":").filter(Boolean);

rmSync(dist, { recursive: true, force: true });
mkdirSync(resolve(dist, "assets"), { recursive: true });
await esbuild.build({entryPoints:[resolve(here,"src/lib/neuralWorker.ts")], bundle:true, minify:true,
  outfile:resolve(dist,"assets/local-inference.js"), format:"iife", target:"es2022"});
cpSync(resolve(here,"node_modules/@wllama/wllama/esm/single-thread/wllama.wasm"),resolve(dist,"assets/local-inference.wasm"));

const options = {
  entryPoints: [resolve(here, "src/main.tsx")], bundle: true, outdir: resolve(dist, "assets"), entryNames: watch ? "app" : "app-[hash]",
  assetNames: "[name]-[hash]", format: "esm", splitting: false, minify: !watch, sourcemap: watch ? "inline" : "linked", target: ["es2022"],
  jsx: "automatic", loader: { ".woff2": "file", ".woff": "file", ".ttf": "file", ".svg": "file", ".png": "file" },
  define: { "process.env.NODE_ENV": JSON.stringify(watch ? "development" : "production") }, nodePaths, metafile: true, logLevel: "warning",
  legalComments: "linked",
};

function writeHtml(meta) {
  const outs = Object.keys(meta.outputs).map((p) => p.split("/dist/")[1] || p.replace(/^.*dist\//, ""));
  const js = outs.find((p) => /assets\/app[^/]*\.js$/.test(p)); const css = outs.find((p) => /assets\/app[^/]*\.css$/.test(p));
  const html = readFileSync(resolve(here, "index.html"), "utf8")
    .replace("<!--CSS-->", css ? `<link rel="stylesheet" href="/${css}" />` : "")
    .replace("<!--JS-->", `<script type="module" src="/${js}"></script>`);
  writeFileSync(resolve(dist, "index.html"), html);
  cpSync(resolve(here, "public"), dist, { recursive: true });
  const files = Object.keys(meta.outputs).map((p) => p.split("/dist/")[1] || p.replace(/^.*dist\//, ""));
  const buildId = createHash("sha256").update(files.sort().join("\n") + html).digest("hex").slice(0, 16);
  writeFileSync(resolve(dist, "build-manifest.json"), JSON.stringify({ format: "qstudio.web-build/1", build_id: buildId,
    generated_at: new Date().toISOString(), assets: files }, null, 2) + "\n");
}

if (watch) {
  const ctx = await esbuild.context({ ...options, plugins: [{ name: "html", setup(b) { b.onEnd((r) => r.metafile && writeHtml(r.metafile)); } }] });
  await ctx.watch();
} else {
  const r = await esbuild.build(options);
  writeHtml(r.metafile);
  await import("./build-site.mjs");
  const size = Object.entries(r.metafile.outputs).filter(([k]) => k.endsWith(".js") || k.endsWith(".css")).map(([k, v]) => `${k.split("/").pop()} ${(v.bytes / 1024).toFixed(0)} KB`);
  console.log("built", size.join(", "));
}
