const {execFileSync}=require('node:child_process');
const fs=require('node:fs/promises');const path=require('node:path');
const {sign,verify}=require('./mac-signing.cjs');
async function main(){
 if(process.platform!=='darwin')throw Error('Build Mac installers on macOS.');
 const publicRelease=process.env.QSTUDIO_PUBLIC_RELEASE==='1';
 const identity=process.env.QSTUDIO_MAC_IDENTITY,profile=process.env.QSTUDIO_NOTARY_PROFILE;
 if(publicRelease && (!identity || !profile))throw Error('Public release blocked: Developer ID identity and notarytool keychain profile are required.');
 const {build,Platform,Arch}=require('electron-builder');
 const {version}=require('./package.json');
 const output=path.resolve(process.env.QSTUDIO_DESKTOP_OUTPUT||path.join(__dirname,'dist-mac'));
 await fs.mkdir(output,{recursive:true});
 await build({projectDir:__dirname,targets:Platform.MAC.createTarget('dir',Arch.arm64),publish:'never',
  config:{directories:{output},extraResources:[{from:path.join(__dirname,'runtime'),to:'runtime'}],mac:{identity:null}}});
 const app=path.join(output,'mac-arm64','Q-Studio.app');
 // Sign only after all app resources and embedded runtimes are in their final location.
 await sign(app,publicRelease,identity);
 const notarize=file=>{
  const receipt=JSON.parse(execFileSync('xcrun',['notarytool','submit',file,'--keychain-profile',profile,'--wait','--output-format','json'],{encoding:'utf8'}));
  if(receipt.status!=='Accepted')throw Error(`Apple notarization rejected the candidate: ${receipt.id||'no request ID'}`);
 };
 if(publicRelease){
  const zip=path.join(output,'notarization-app.zip');
  execFileSync('ditto',['-c','-k','--sequesterRsrc','--keepParent',app,zip],{stdio:'inherit'});
  notarize(zip);await fs.rm(zip,{force:true});
  execFileSync('xcrun',['stapler','staple',app],{stdio:'inherit'});
  execFileSync('xcrun',['stapler','validate',app],{stdio:'inherit'});
  execFileSync('spctl',['--assess','--type','execute','--verbose=4',app],{stdio:'inherit'});
 }

 const stage=path.join(output,'dmg-stage');await fs.rm(stage,{recursive:true,force:true});await fs.mkdir(stage);
 await fs.cp(app,path.join(stage,'Q-Studio.app'),{recursive:true,verbatimSymlinks:true});
 await fs.symlink('/Applications',path.join(stage,'Applications'));
 verify(path.join(stage,'Q-Studio.app'));
 const dmg=path.join(output,`Q-Studio-${version}-arm64${publicRelease?'':'-internal'}.dmg`);
 await fs.rm(dmg,{force:true});
 execFileSync('hdiutil',['create','-volname','Q-Studio','-srcfolder',stage,'-format','UDZO','-ov',dmg],{stdio:'inherit'});
 execFileSync('hdiutil',['verify',dmg],{stdio:'inherit'});
 if(publicRelease){
  execFileSync('codesign',['--force','--sign',identity,'--timestamp',dmg],{stdio:'inherit'});
  execFileSync('codesign',['--verify','--strict',dmg],{stdio:'inherit'});
  notarize(dmg);
  execFileSync('xcrun',['stapler','staple',dmg],{stdio:'inherit'});
  execFileSync('xcrun',['stapler','validate',dmg],{stdio:'inherit'});
  execFileSync('spctl',['--assess','--type','open','--context','context:primary-signature','--verbose=4',dmg],{stdio:'inherit'});
 }
 await fs.rm(stage,{recursive:true,force:true});
 console.log(publicRelease?'Notarized public candidate built; clean-device Gatekeeper qualification is still required.':'Internal ad-hoc signed candidate built. NOT notarized and NOT a Gatekeeper-approved public release.');
 console.log(dmg);
}
if(require.main===module)main().catch(e=>{console.error(e);process.exitCode=1;});
module.exports={main};
