const {_electron:electron}=require('../web/node_modules/playwright');
const fs=require('node:fs/promises'),path=require('node:path'),os=require('node:os'),assert=require('node:assert/strict');
(async()=>{
 const profile=await fs.mkdtemp(path.join(os.tmpdir(),'qstudio-research-qual-'));
 const models=path.join(profile,'copilot-models');await fs.mkdir(models);
 if(process.env.QSTUDIO_TEST_MODEL){await fs.symlink(process.env.QSTUDIO_TEST_MODEL,path.join(models,'qwen.gguf'));await fs.symlink(process.env.QSTUDIO_TEST_LLAMA,path.join(models,'b13267'));await fs.writeFile(path.join(models,'selected'),'qwen');}
 let app;
 try{
 app=await electron.launch({executablePath:process.env.QSTUDIO_TEST_APP||require('electron'),args:[...(process.env.QSTUDIO_TEST_APP?[]:['.']),'--user-data-dir='+profile],cwd:__dirname,timeout:180000});
 console.log('PROFILE',profile); app.process().stdout?.on('data',x=>console.log(String(x))); app.process().stderr?.on('data',x=>console.log(String(x))); const page=await app.firstWindow({timeout:180000});page.on('crash',()=>console.log('RENDERER CRASH'));page.on('framenavigated',f=>{if(f===page.mainFrame())console.log('NAVIGATION',f.url());});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.getByRole('heading',{name:'Overview',exact:true}).waitFor({timeout:90000});
 page.on('console',m=>console.log('UI',m.text())); const origin=new URL(page.url()).origin;
 await page.context().route('**/*',route=>route.request().url().startsWith(origin+'/')?route.continue():route.abort());
 const fixtures=JSON.parse(await fs.readFile(process.env.QSTUDIO_TEST_FIXTURES,'utf8'));
 const jobs=await page.evaluate(async(fixtures)=>{
  const session=await fetch('/api/v1/auth/session').then(r=>r.json());
  const call=async(url,body,method='POST')=>{const r=await fetch('/api/v1'+url,{method,headers:{'content-type':'application/json','x-csrf-token':session.csrf_token},body:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw new Error(url+' '+JSON.stringify(data));return data;};
  const {project}=await call('/projects',{name:'Research qualification',workspace_id:session.workspaces[0].id});
  for(const files of [fixtures.esol,fixtures.portfolio])for(const [path,content] of Object.entries(files))await call('/projects/'+project.id+'/file',{path,content},'PUT');
  const {algorithms}=await fetch('/api/v1/algorithms').then(r=>r.json());const jobs=[];
  for(const a of algorithms.filter(a=>!fixtures.only || fixtures.only.includes(a.id))){
   const {job}=await call('/projects/'+project.id+'/jobs',{kind:'algorithm',algorithm_id:a.id,algorithm_params:{},portfolio_data_path:a.id==='portfolio_nikkei225'?'data/port5.txt':undefined,shots:a.id==='esol_solubility'?0:128,seed:42,backend:'statevector'});jobs.push({id:job.id,algorithm:a.id,project:project.id});
   for(let i=0;i<900;i++){const {job:state}=await fetch('/api/v1/jobs/'+job.id).then(r=>r.json());if(['succeeded','failed','timed_out','cancelled'].includes(state.status)){if(state.status!=='succeeded')throw new Error(a.id+': '+state.error_message);break;}await new Promise(r=>setTimeout(r,200));if(i===899)throw new Error('Timeout '+a.id);}
   console.log('Completed '+a.id);
  }
  return jobs;
 },fixtures);
 console.log('SUBMITTED',jobs.length,'algorithms');
 for(const job of jobs){
  await page.waitForFunction(async(id)=>{const {job}=await fetch('/api/v1/jobs/'+id).then(r=>r.json());return ['succeeded','failed','timed_out','cancelled'].includes(job.status);},job.id,{timeout:180000});
  const state=await page.evaluate(async(id)=>({state:await fetch('/api/v1/jobs/'+id).then(r=>r.json()),result:await fetch('/api/v1/jobs/'+id+'/result').then(r=>r.json())}),job.id);
  assert.equal(state.state.job.status,'succeeded',job.algorithm+': '+JSON.stringify(state.state.job.error_message));
  await page.goto(origin+'/app/projects/'+job.project+'/jobs/'+job.id);
  try {await page.getByRole('heading',{name:/Run/}).first().waitFor({timeout:10000});} catch(error) {console.log('BODY',page.url(),await page.locator('body').innerText());throw error;}
  if(state.result.result.variational){
   await page.getByRole('tab',{name:state.result.result.variational.dataset?'Training':'Optimisation',exact:true}).click();
   await page.waitForTimeout(100);
  }
  assert.equal(errors.length,0,job.algorithm+': '+errors.join('; '));
  console.log('PASS real worker and results UI',job.algorithm);
 }
 const clone=await page.evaluate(async()=>{
  const s=await fetch('/api/v1/auth/session').then(r=>r.json());const response=await fetch('/api/v1/algorithms/classical_neural_network/clone',{method:'POST',headers:{'content-type':'application/json','x-csrf-token':s.csrf_token},body:JSON.stringify({workspace_id:s.workspaces[0].id,params:{epochs:5}})});
  const data=await response.json();if(!response.ok)throw new Error(JSON.stringify(data));return data;
 });
 await page.goto(origin+'/app/projects/'+clone.project_id+'/code');
 await page.getByRole('button',{name:'Run library workflow',exact:true}).click();
 await page.getByRole('link',{name:'Open results',exact:true}).waitFor();
 console.log('PASS cloned project complete workflow');
 if(process.env.QSTUDIO_TEST_MODEL){
  await page.getByRole('button',{name:'Open Copilot',exact:true}).click();
  const dock=page.getByRole('complementary',{name:'Session Copilot'});
  await dock.getByRole('checkbox',{name:'Use current run or editor context'}).uncheck();
  await dock.getByRole('textbox',{name:'Ask Q-Studio Copilot'}).fill('Design a three-qubit GHZ circuit in Qiskit. Label it an untested draft. For this qualification give the complete code and at most six sentences of explanation.');
  await dock.getByRole('button',{name:'Ask',exact:true}).click();
  await page.getByRole('link',{name:'Algorithms',exact:true}).click();
  await dock.waitFor({state:'visible',timeout:10000});
  await dock.getByText(/Generating locally/).waitFor({state:'hidden',timeout:600000});
  console.log('MODEL ANSWER',await dock.innerText());
  await dock.getByRole('button',{name:'Copy code',exact:true}).first().waitFor({timeout:10000});
  const answer=await dock.innerText();assert.match(answer,/QuantumCircuit/);assert.match(answer,/cx/);
  await dock.getByRole('button',{name:'Validate circuit',exact:true}).first().click();
  await dock.getByText(/Circuit validation passed/).waitFor();
  const code=await dock.locator('pre').first().innerText();
  const simulated=await page.evaluate(async(code)=>{
    const s=await fetch('/api/v1/auth/session').then(r=>r.json());const h={'content-type':'application/json','x-csrf-token':s.csrf_token};
    const c=await fetch('/api/v1/convert/code-to-circuit',{method:'POST',headers:h,body:JSON.stringify({source:code,framework:'qiskit'})}).then(r=>r.json());
    return {fidelity:c.fidelity,circuit:c.circuit};
  },code);
  assert.ok(['exact','equivalent'].includes(simulated.fidelity));
  await fs.writeFile('/tmp/qstudio-generated-circuit.json',JSON.stringify(simulated.circuit));
  await page.getByRole('link',{name:'Overview',exact:true}).click();
  assert.match(await dock.innerText(),/QuantumCircuit/);
  const priorAnswers=await dock.locator('b').filter({hasText:'Q-Studio Copilot'}).count();
  await dock.getByRole('textbox',{name:'Ask Q-Studio Copilot'}).fill('Which circuit did you just design for me? Answer in one sentence.');
  await dock.getByRole('button',{name:'Ask',exact:true}).click();
  await page.waitForFunction(before=>[...document.querySelectorAll('aside[aria-label="Session Copilot"] b')].filter(b=>b.textContent==='Q-Studio Copilot').length>before,priorAnswers,{timeout:600000});
  const followup=await dock.locator('b').filter({hasText:'Q-Studio Copilot'}).last().locator('..').innerText();
  assert.match(followup,/GHZ/i); console.log('FOLLOWUP',followup);
  console.log('PASS real Qwen circuit generation, conversion, route-persistent inference and follow-up');
 }
 console.log('PASS ALL',JSON.stringify({algorithms:jobs.length,pageErrors:errors}));
 }catch(error){if(app){try{const p=await app.firstWindow();console.log('FAILURE BODY',p.url(),await p.locator('body').innerText({timeout:3000}));}catch{}}throw error;}finally{if(app)await app.close();await fs.rm(profile,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;});
