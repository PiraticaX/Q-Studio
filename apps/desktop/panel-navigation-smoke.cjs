const {_electron:electron}=require('../web/node_modules/playwright');const fs=require('node:fs/promises'),path=require('node:path'),os=require('node:os'),assert=require('node:assert/strict');
(async()=>{const profile=await fs.mkdtemp(path.join(os.tmpdir(),'qstudio-panel-'));let app;try{
 app=await electron.launch({executablePath:process.argv[2]||require('electron'),args:[...(process.argv[2]?[]:['.']),'--user-data-dir='+profile],cwd:__dirname,timeout:180000});const page=await app.firstWindow({timeout:180000});page.on('pageerror',e=>console.log('ERROR',e.message));page.on('crash',()=>console.log('CRASH'));page.on('framenavigated',f=>{if(f===page.mainFrame())console.log('NAV',f.url());});
 await page.getByRole('heading',{name:'Overview',exact:true}).waitFor({timeout:60000});
 await page.getByRole('button',{name:'Open Copilot',exact:true}).click();
 const panel=page.getByRole('complementary',{name:'Session Copilot'});
 await panel.getByRole('checkbox',{name:'Use current run or editor context'}).uncheck();
 await page.getByRole('link',{name:'Algorithms',exact:true}).click();
 await panel.waitFor({timeout:5000});assert.equal(await panel.getByRole('checkbox').isChecked(),false);
 await page.getByRole('link',{name:'Overview',exact:true}).click();await panel.waitFor({timeout:5000});
 console.log('PASS persistent dock and general-chat choice across navigation');
 }catch(error){if(app){const page=await app.firstWindow();console.log('BODY',await page.locator('body').innerText());}throw error;}finally{if(app)await app.close();await fs.rm(profile,{recursive:true,force:true});}})().catch(e=>{console.error(e);process.exitCode=1});
