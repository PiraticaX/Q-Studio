import test from 'node:test';
import assert from 'node:assert/strict';
import {buildSync} from 'esbuild';
const code=buildSync({entryPoints:[new URL('src/lib/copilotSession.ts',import.meta.url).pathname],bundle:true,write:false,format:'esm'}).outputFiles[0].text;
const {readChat,changeChat,followRun,followDocument,subscribeChat}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
test('workspace conversation survives view subscriptions and pending updates',()=>{
 let signals=0;const off=subscribeChat(()=>signals++);
 changeChat('a',{input:'draft',messages:[{role:'user',text:'Design GHZ'}],busy:true});off();
 followRun('a',{j:{id:'run1',status:'running'},logs:[]});
 changeChat('a',{messages:[...readChat('a').messages,{role:'assistant',text:'Circuit draft'}],busy:false});
 const off2=subscribeChat(()=>{});
 assert.equal(readChat('a').messages.length,2);assert.equal(readChat('a').input,'draft');
 assert.equal(readChat('a').busy,false);assert.equal(signals,1);
 assert.deepEqual(readChat('b').messages,[]);
 followDocument('a','Circuit draft','h q0; cx q0 q1');
 assert.equal(readChat('a').context.j,undefined);assert.equal(readChat('a').context.document.title,'Circuit draft');
 assert.equal(readChat('a').messages.length,2);off2();
});
