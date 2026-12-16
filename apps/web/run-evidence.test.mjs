import test from "node:test";
import assert from "node:assert/strict";
import { buildSync } from "esbuild";
const code = buildSync({entryPoints: [new URL("src/lib/runEvidence.ts", import.meta.url).pathname], bundle: true, write:false, format:"esm"}).outputFiles[0].text;
const {runEvidence, checkedAnswer, scientificWarnings} = await import("data:text/javascript;base64,"+Buffer.from(code).toString("base64"));

test("run facts distinguish observed shots, simulator probability and missing objectives", () => {
  const evidence = runEvidence({id:"sample", kind:"source", status:"succeeded", shots:1024}, {
    result:{counts:{"000000":144,"111111":880},probabilities:{"000000":0.1437}},
    source_hash:"sha256:9518d08f8d4267d1e04dd7809e6b74fe19e07629d77092e1b935d181d670d97f",
  }, []);
  const counts = evidence.find(e=>e.id==="counts");
  assert.match(counts.facts, /144 of 1024 shots, sampled 14.06%, exact simulator probability 14.37%/);
  assert.match(evidence.find(e=>e.id==="esol-encoding").facts,/No fitted model/);
  assert.match(evidence.find(e=>e.id==="scope").facts,/counts alone/i);
  assert.equal(checkedAnswer(JSON.stringify({text:"144 shots, sampled 14.06%.", sources:["counts"]}),evidence).text,"144 shots, sampled 14.06%.");
  assert.equal(checkedAnswer(JSON.stringify({text:"Predicted solubility 99.", sources:["counts"]}),evidence),null);
  assert.equal(checkedAnswer(JSON.stringify({text:"Succeeded.", sources:["invented"]}),evidence),null);
  assert.equal(checkedAnswer(JSON.stringify({text:"The portfolio did not reach the optimum.", sources:["scope"]}),evidence),null);
});

test("circuit question selects the real qubit operations and failure evidence", () => {
  const evidence = runEvidence({id:"failed",status:"failed"}, {
    circuit:{num_qubits:2,num_clbits:2,operations:[{gate:"h",qubits:[0]},{gate:"cx",qubits:[0,1]},{gate:"measure",qubits:[1],clbits:[1]}]},
  },[{line:"Worker stopped."}],"What happend on q1?");
  assert.match(evidence.find(e=>e.id==="circuit").facts,/cx on q0, q1/);
  assert.doesNotMatch(evidence.find(e=>e.id==="circuit").facts,/h on q0/);
  const failure=runEvidence({id:"failed",status:"failed"},null,[],"Why did this fail?");
  assert.match(failure.find(e=>e.id==="failure").facts,/does not establish the cause/);
});


test("long answers cannot bypass factual numeric checks; proposed circuits are explicit drafts",()=>{
 const evidence=[{id:"run",tab:"overview",title:"Run",facts:"4096 shots"}];
 assert.equal(checkedAnswer(JSON.stringify({text:"Context. ".repeat(100)+"999999 shots",sources:["run"]}),evidence),null);
 assert.ok(checkedAnswer(JSON.stringify({text:"Proposed, unexecuted draft: ```python\nqc = QuantumCircuit(3, 3)\n```",sources:["run"]}),evidence,true));
});

test("entanglement caveats are independent of model claims",()=>{
 assert.equal(scientificWarnings("Checking the probability distribution is sufficient for GHZ entanglement; calculate concurrence.").length,2);
 assert.deepEqual(scientificWarnings("The learning rate is proposed for training."),[]);
});
