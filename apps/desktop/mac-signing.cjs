const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const MACHO = new Set(['feedface','feedfacf','cefaedfe','cffaedfe','cafebabe','bebafeca','cafebabf','bfbafeca']);
function nativeFiles(root) {
  const files=[];
  function walk(dir) { for(const e of fs.readdirSync(dir,{withFileTypes:true})) {
    const file=path.join(dir,e.name);if(e.isSymbolicLink())continue;
    if(e.isDirectory())walk(file);else if(e.isFile()) {
      const fd=fs.openSync(file,'r'),magic=Buffer.alloc(4);try{fs.readSync(fd,magic,0,4,0);}finally{fs.closeSync(fd);}
      if(MACHO.has(magic.toString('hex')))files.push(file);
    }
  }} walk(root);return files.sort((a,b)=>b.split(path.sep).length-a.split(path.sep).length);
}
function verify(app,run=execFileSync) {
  run('codesign',['--verify','--deep','--strict','--verbose=2',app],{stdio:'inherit'});
  for(const file of nativeFiles(app))run('codesign',['--verify','--strict',file],{stdio:'inherit'});
}
async function sign(app,publicRelease,identity,run=execFileSync) {
  if(publicRelease && (!identity || !identity.startsWith('Developer ID Application:')))throw Error('Public Mac releases require a Developer ID Application identity.');
  const {signAsync}=require('@electron/osx-sign');
  await signAsync({app,identity:publicRelease?identity:'-',identityValidation:false,platform:'darwin',
    hardenedRuntime:publicRelease,preAutoEntitlements:false,timestamp:publicRelease?undefined:false,
    binaries:nativeFiles(app),optionsForFile:()=>({hardenedRuntime:publicRelease,
      entitlements:path.join(__dirname,'entitlements.mac.plist')})});
  verify(app,run);
}
module.exports={nativeFiles,verify,sign};
