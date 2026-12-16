const { _electron: electron } = require('../web/node_modules/playwright');
const fs = require('node:fs/promises');
const assert = require('node:assert/strict');
const path = require('node:path');
(async()=>{
  assert.ok(process.argv[2] && process.argv[3], 'Supply the pinned Qwen GGUF and extracted llama runtime directory');
  const profile = await fs.mkdtemp(path.join(require('node:os').tmpdir(),'qstudio-real-copilot-'));
  const models = path.join(profile,'copilot-models');
  await fs.mkdir(models);
  await fs.link(process.argv[2],path.join(models,'qwen.gguf'));
  await fs.symlink(process.argv[3],path.join(models,'b13267'));
  await fs.writeFile(path.join(models,'selected'),'qwen');
  const repo=path.resolve(__dirname,'../..');
  let app;
  try {
    app = await electron.launch({args:[...(process.env.QSTUDIO_TEST_APP?[]:['.']), '--user-data-dir='+profile], cwd:__dirname,
      executablePath:process.env.QSTUDIO_TEST_APP || require('electron'),
      env:{...process.env,QSTUDIO_DESKTOP_PYTHON:process.env.QSTUDIO_DESKTOP_PYTHON || repo+'/.venv/bin/python',QSTUDIO_DESKTOP_PG_BIN:process.env.QSTUDIO_DESKTOP_PG_BIN},timeout:60000});
    const page=await app.firstWindow();
    await page.getByRole('heading',{name:'Overview',exact:true}).waitFor({timeout:60000});
    const origin=new URL(page.url()).origin;
    page.on("framenavigated", frame=>{ if(frame===page.mainFrame()) console.log("Navigation",new URL(frame.url()).pathname); });
    page.on("pageerror", error=>console.log("Page error",error.message));

    // Block external renderer requests while leaving the app's own loopback reachable.

    await page.context().route('**/*',route=>route.request().url().startsWith(origin+'/') ? route.continue() : route.abort());
    const project=await page.evaluate(async()=>{
      const s=await (await fetch('/api/v1/auth/session')).json();
      const call=async(url,data,method='POST')=>{
        const r=await fetch('/api/v1'+url,{method,headers:{'content-type':'application/json','x-csrf-token':s.csrf_token},body:JSON.stringify(data)});
        const json=await r.json(); if(!r.ok) throw new Error(JSON.stringify(json));return json;
      };
      const {project}=await call('/projects',{name:'Molecule qualification',workspace_id:s.workspaces[0].id});
      await call('/projects/'+project.id+'/file',{path:'hydrogen.xyz',content:'2\nFixture\nH 0 0 0\nH 0.735 0 0\n'},'PUT');
      await call('/projects/'+project.id+'/file',{path:'ethanol.smi',content:'CCO\n'},'PUT');
      await call('/projects/'+project.id+'/file',{path:'invalid.xyz',content:'2\nMalformed\nH 0 0 0\n'},'PUT');
      window.testJob=async (paths)=>call('/projects/'+project.id+'/jobs',{kind:'algorithm',algorithm_id:'bell',structure_paths:paths,shots:128,seed:42});
      window.testEdit=async()=>call('/projects/'+project.id+'/file',{path:'hydrogen.xyz',base_revision:1,content:'2\nEdited\nH 0 0 0\nH 9 0 0\n'},'PUT');
      return project;
    });
    await assert.rejects(page.evaluate(()=>window.testJob(['invalid.xyz'])),/XYZ atom count/);
    const {job:bare}=await page.evaluate(()=>window.testJob([]));
    const {job:linked}=await page.evaluate(()=>window.testJob(['hydrogen.xyz','ethanol.smi']));
    await page.evaluate(()=>window.testEdit());
    const show=async(job)=>{
      await page.goto(origin+'/app/projects/'+project.id+'/jobs/'+job.id);
      await page.getByRole('heading',{name:'Measurement outcomes'}).waitFor({timeout:40000});
    };
    await show(bare);
    assert.equal(await page.getByText('Molecule',{exact:true}).count(),0);
    await show(linked);
    await page.getByText('Molecule',{exact:true}).click();
    await page.getByRole('img',{name:/3D atomic coordinates/}).waitFor();
    await page.getByRole('button',{name:'Rotate right'}).click();
    await page.getByText('Atomic coordinates',{exact:true}).click();
    await page.getByText('0.735',{exact:true}).waitFor();
    await page.getByLabel('Molecule or geometry').selectOption({index:1});
    await page.getByRole('img',{name:/2D molecular structure/}).waitFor();
    assert.equal(await page.getByText('The molecular graph could not be drawn.').count(),0);
    console.log('PASS: XYZ snapshots, invalid XYZ, conditional tab, 3D rotation and imported 2D SMILES');
    await page.goto(origin+'/app/projects/'+project.id+'/code');
    await page.getByText('Link molecule files to this run',{exact:true}).click();
    await page.getByRole('checkbox',{name:'hydrogen.xyz',exact:true}).check();
    await page.getByRole('button',{name:'Run',exact:true}).click();
    await page.getByRole('link',{name:'Open results',exact:true}).click();
    await page.getByRole('heading',{name:'Measurement outcomes'}).waitFor({timeout:40000});
    await page.getByText('Molecule',{exact:true}).click();
    await page.getByRole('img',{name:/3D atomic coordinates/}).waitFor();
    console.log('PASS: link saved XYZ and execute through Code UI');
    await show(linked);
    await page.getByRole('button',{name:'Q-Studio Copilot',exact:true}).click();
    const ask=page.getByRole('textbox',{name:'Ask Q-Studio Copilot'});
    await ask.fill('How many shots did this circut run?');
    const start=Date.now();
    await page.getByRole('button',{name:'Ask',exact:true}).click();
    await page.getByRole('button',{name:'Stop answer'}).waitFor({state:'hidden',timeout:210000});
    const panel=page.locator('section.panel').filter({has:page.getByRole('heading',{name:'Q-Studio Copilot',exact:true})});
    await page.getByText('How many shots did this circut run?',{exact:true}).waitFor(); const answer=(await panel.innerText());
    console.log('REAL QWEN',Date.now()-start,'ms',answer.slice(-1200));
    assert.ok(answer.includes('128') && !answer.includes('did not produce an answer'));
    await show(bare);
    await page.getByRole('button',{name:'Q-Studio Copilot',exact:true}).click();
    assert.equal(await page.getByText('How many shots did this circut run?',{exact:true}).count(),0);
    await page.getByRole('link',{name:'Q-Studio Copilot',exact:true}).first().click();
    await page.getByRole('heading',{name:'Q-Studio Copilot',exact:true}).first().waitFor();
    assert.equal(await page.getByText(/Verified Q-Studio knowledge/i).count(),0);
    console.log('PASS: native Qwen model, grounded answer, isolated chat, retired Knowledge surface');
  } finally { if(app) await app.close(); await fs.rm(profile,{force:true,recursive:true}); }
})().catch(e=>{console.error(e);process.exitCode=1;});
