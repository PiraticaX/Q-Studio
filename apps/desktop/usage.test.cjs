const { test } = require("node:test");
const assert = require("node:assert/strict");
const { mkdtemp, readFile, rm } = require("node:fs/promises");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { createUsage } = require("./usage.cjs");

test("opt-in sends a minimal daily event; withdrawal resets the identifier", async t => {
  const folder = await mkdtemp(join(tmpdir(), "qstudio-usage-"));
  t.after(() => rm(folder, {recursive:true, force:true}));
  const calls = [];
  const client = createUsage({folder, endpoint:"https://metrics.example.invalid/events", version:"1.1.0",
    fetcher:async (_url,r) => { calls.push(JSON.parse(r.body)); return {ok:true}; }});
  await client.send();
  assert.equal(calls.length, 0);
  await assert.rejects(readFile(join(folder,"usage.json")), {code:"ENOENT"});
  client.consent(true);
  await new Promise(setImmediate);
  await client.send();
  assert.equal(calls.length, 1);
  assert.deepEqual(Object.keys(calls[0]).sort(), ["app_version","day","event","installation_id","platform","schema_version"]);
  client.consent(false);
  await client.send();
  assert.equal(calls.length, 1);
  client.consent(true);
  await new Promise(setImmediate);
  assert.equal(calls.length, 2);
  assert.notEqual(calls[0].installation_id,calls[1].installation_id);
});
