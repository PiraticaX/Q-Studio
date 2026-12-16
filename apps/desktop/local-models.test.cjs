const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { createLocalModels } = require("./local-models.cjs");

test("model operations reject absent, unsupported and unverified files", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "qstudio-model-test-"));
  const models = createLocalModels(root);
  try {
    const state = await models.status();
    assert.equal(state.models.length, 2);
    assert.ok(state.models.every(model => !model.installed));
    await assert.rejects(models.select("qwen"), /Install/);
    await assert.rejects(models.remove("../../other"), /Unknown local model/);
    await assert.rejects(models.chat([{role:"user",content:"Hello"}]), /select/);
    await fs.writeFile(path.join(root, "qwen.gguf"), "wrong file");
    assert.equal((await models.status()).models[0].installed, false);
    await models.remove("qwen");
    assert.equal((await models.status()).selected, "");
  } finally {
    models.close();
    await fs.rm(root, {recursive:true, force:true});
  }
});

test("model install enforces available device memory", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "qstudio-model-memory-"));
  const models = createLocalModels(root, {memory: 1});
  try {
    await assert.rejects(models.install("qwen"), /memory or platform/);
    assert.equal((await models.status()).transfer, null);
  } finally {
    models.close();
    await fs.rm(root, {recursive:true, force:true});
  }
});

test("an installed-size model with a bad checksum cannot launch", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "qstudio-model-corrupt-"));
  const models = createLocalModels(root, {memory: 8 * 1024 ** 3});
  try {
    const executable = process.platform === "win32" ? "llama-server.exe" : "llama-server";
    await fs.mkdir(path.join(root, "b13267"));
    await fs.writeFile(path.join(root, "b13267", executable), "must never execute");
    await fs.writeFile(path.join(root, "qwen.gguf"), "");
    await fs.truncate(path.join(root, "qwen.gguf"), require("./local-models.json").qwen.bytes);
    await models.select("qwen");
    await assert.rejects(models.chat([{role:"system",content:"Explain a circuit."},{role:"user",content:"Hello"}]), /checksum failed/);
  } finally {
    models.close();
    await fs.rm(root, {recursive:true, force:true});
  }
});
