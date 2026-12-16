// Exercise an unpacked application binary through its real Electron renderer.
const { _electron: electron } = require("../web/node_modules/playwright");
const { mkdtemp, readFile, rm } = require("node:fs/promises");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const assert = require("node:assert/strict");

(async () => {
  const profile = await mkdtemp(join(tmpdir(), "qstudio-installed-"));
  try {
    let jobId;
    for (let launch = 0; launch < 2; launch++) {
      const app = await electron.launch({executablePath: process.argv[2],
        args: [`--user-data-dir=${profile}`], timeout: 180000});
      try {
        const page = await app.firstWindow({timeout: 180000});
        await page.getByRole("heading", {name: "Overview", exact: true}).waitFor({timeout: 60000});
        assert.equal(await page.evaluate(() => !!window.qstudioDesktop), true);
        const result = await page.evaluate(async ({jobId}) => {
          const s = await fetch("/api/v1/auth/session").then(r => r.json());
          const call = async (url, body) => {
            const response = await fetch("/api/v1" + url, body ? {method: "POST",
              headers: {"content-type":"application/json","x-csrf-token":s.csrf_token},
              body: JSON.stringify(body)} : undefined);
            if (!response.ok) throw new Error(url + ": " + response.status);
            return response.json();
          };
          if (!jobId) {
            const {project} = await call("/projects", {name:"Desktop installer test", workspace_id:s.workspaces[0].id});
            const {job} = await call(`/projects/${project.id}/jobs`, {kind:"algorithm", algorithm_id:"bell", seed:42, shots:128});
            jobId = job.id;
            for (let i=0;i<120;i++) {
              const {job:state} = await call(`/jobs/${jobId}`);
              if (state.status === "succeeded") break;
              if (["failed","cancelled","timed_out"].includes(state.status)) throw new Error(state.error_message);
              await new Promise(r => setTimeout(r,250));
            }
          }
          const {job} = await call(`/jobs/${jobId}`);
          const output = await call(`/jobs/${jobId}/result`);
          const exported = await fetch(`/api/v1/jobs/${jobId}/export?format=json`);
          return {jobId, project:job.project_id, status:job.status, result:!!output.result, exported:exported.ok};
        }, {jobId});
        assert.equal(result.status, "succeeded");
        assert.equal(result.result && result.exported, true);
        jobId = result.jobId;
        await page.goto(new URL(`/app/projects/${result.project}/jobs/${jobId}`, page.url()).href);
        await page.getByText("Measurement outcomes", {exact:true}).first().waitFor();
        console.log(`Packaged app phase ${launch+1} passed`);
      } finally { await app.close(); }
    }
  } catch (error) {
    const log = await readFile(join(profile, "research", "startup.log"), "utf8").catch(() => "");
    if (log) console.error(log.slice(-5500));
    throw error;
  } finally { await rm(profile, {recursive:true, force:true}); }
})().catch(error => {console.error(error); process.exitCode = 1;});
