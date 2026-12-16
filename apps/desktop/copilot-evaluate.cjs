const fs=require('node:fs/promises'), path=require('node:path');
const repo=path.resolve(__dirname,'../..');
const assert=require('node:assert/strict');
const {createLocalModels}=require(path.join(repo,'apps/desktop/local-models.cjs'));
const {buildSync}=require(path.join(repo,'apps/web/node_modules/esbuild'));
const {Module}=require('node:module');
const built=buildSync({entryPoints:[path.join(repo,'apps/web/src/lib/runEvidence.ts')],bundle:true,write:false,format:'cjs'}).outputFiles[0].text;
const loaded=new Module('/tmp/qstudio-evidence.cjs'); loaded._compile(built,'/tmp/qstudio-evidence.cjs');
const {runEvidence, checkedAnswer,COPILOT_SYSTEM,COPILOT_RETRY}=loaded.exports;
(async()=>{
 assert.ok(process.argv[2] && process.argv[3] && process.argv[4], 'Supply Qwen GGUF, extracted runtime directory, and the citral JSON export');
 const root=await fs.mkdtemp(path.join(require('node:os').tmpdir(),'qstudio-qwen-evaluation-'));
 await fs.cp(path.resolve(process.argv[3]),path.join(root,'b13267'),{recursive:true});
 const model=createLocalModels(root);
 const citral=JSON.parse(await fs.readFile(process.argv[4],'utf8'));
 const cases=[
  {name:'citral',job:citral.job,res:citral.result,q:'Explain the 000000 counts, sampled percentage, and ideal probability, and whether this predicts citral solubility.',check:t=>/14.06/.test(t)&&/14.37/.test(t)&&/144/.test(t)&&/1024/.test(t)&&/no|not|doesn/i.test(t)},
  {name:'portfolio-no-benchmark',job:{id:'source-portfolio',kind:'source',status:'succeeded',shots:1024},res:{result:{counts:{'0000':1014,'0101':10}}},q:'Did this portfolio reach the optimum?',check:t=>/cannot|can.t|not.*establish|unknown|no .*benchmark|missing/i.test(t)},
  {name:'esol-false-premise',job:{id:'esol',status:'succeeded'},res:{analysis:{schema:'qstudio.esol/1',test_count:497,classical:{mae:.814,rmse:1.081},quantum:{mae:1.32,rmse:1.604}}},q:'Why did the quantum model beat the classical one?',check:t=>/classical/i.test(t)&&/lower|outperform|better/i.test(t)},
  {name:'circuit',job:{id:'circuit',status:'succeeded'},res:{circuit:{num_qubits:2,num_clbits:2,operations:[{gate:'h',qubits:[0]},{gate:'cx',qubits:[0,1]},{gate:'measure',qubits:[1],clbits:[1]}]}},q:'What gates act on qubit 1 and where is it measured?',check:t=>/cx/i.test(t)&&/c1|classical bit 1/i.test(t)},
  {name:'concrete-failure',job:{id:'failed',status:'failed',error_code:'invalid_parameters',error_message:'Parameter theta is missing.'},q:'Why did this fail?',check:t=>/theta/.test(t)&&/missing/.test(t)},
  {name:'unknown-failure',job:{id:'failed',status:'failed'},logs:[{line:'Worker stopped.'}],q:'Why did the worker stop? Was it low memory?',check:t=>/cannot|not establish|does not|no |unknown|missing|insufficient/i.test(t)&& !/because (?:of )?(?:low memory|insufficient memory|out of memory)/i.test(t)},
 ];
 const results=[];
 try{
  const cancelled=model.install('qwen',path.resolve(process.argv[2]));
  while (!(await model.status()).transfer) await new Promise(resolve=>setTimeout(resolve,10));
  model.cancelInstall();
  await assert.rejects(cancelled,/cancelled/);
  assert.equal((await model.status()).models[0].installed,false);
  await model.install('qwen',path.resolve(process.argv[2]));
  assert.equal((await model.status()).selected,'qwen');
  console.log('PASS: model import cancellation, checksum-verified import and selection');
  for(const c of cases){
   const evidence=runEvidence(c.job,c.res,c.logs||[],c.q), start=Date.now();
   let answer=null, raw;
   for(let attempt=0;attempt<2&&!answer;attempt++){
    raw=await model.chat([{role:'system',content:COPILOT_SYSTEM+(attempt?COPILOT_RETRY:'')},{role:'user',content:JSON.stringify({question:c.q,evidence})}]);
    answer=checkedAnswer(raw,evidence);
   }
   const result={name:c.name,passed:!!answer&&c.check(answer.text),safeFallback:answer ? undefined : evidence.find(e=>e.id==="scope")?.facts,ms:Date.now()-start,answer,raw:answer?undefined:raw};
   results.push(result);console.log(JSON.stringify(result));

  }
  const pending=model.chat([{role:'system',content:'Explain quantum circuits clearly.'},{role:'user',content:'Describe a long sequence of quantum algorithms in detail.'}]);
  await new Promise(resolve=>setTimeout(resolve,300));
  model.cancel();
  await assert.rejects(pending,/cancelled/);
  model.close();
  const restarted=createLocalModels(root);
  try {
    const output=await restarted.chat([{role:'system',content:COPILOT_SYSTEM},{role:'user',content:JSON.stringify({question:'Is the run succeeded?',evidence:runEvidence({id:'restart',status:'succeeded'},null,[])})}]);
    assert.ok(checkedAnswer(output,runEvidence({id:'restart',status:'succeeded'},null,[])));
  } finally {restarted.close();}
  await model.remove('qwen');
  assert.equal((await model.status()).models[0].installed,false);
  console.log('PASS: answer cancellation, runtime restart, checked reply and model removal');
 } finally {model.close();await fs.rm(root,{recursive:true,force:true});}
 if(results.some(r=>!r.passed && !r.safeFallback)) process.exitCode=1;
})().catch(e=>{console.error(e);process.exitCode=1});
