const { build, Platform, Arch } = require('electron-builder');
const { execFileSync } = require('node:child_process');
const { resolve } = require('node:path');
const { version, build: config } = require('./package.json');

async function main() {
  const runtime = resolve(__dirname, process.argv[2] || 'runtime');
  const output = resolve(__dirname, 'dist-win');
  await build({
    projectDir: __dirname,
    targets: Platform.WINDOWS.createTarget('dir', Arch.x64),
    config: {
      ...config,
      directories: { output },
      extraResources: [{ from: runtime, to: 'runtime' }],
      win: { ...config.win, signAndEditExecutable: false },
    },
    publish: 'never',
  });
  const define = process.platform === 'win32' ? '/D' : '-D';
  const installer = resolve(output, `Q-Studio-${version}-windows-x64-setup.exe`);
  execFileSync(process.env.MAKENSIS || 'makensis', [
    `${define}VERSION=${version}`, `${define}APP_DIR=${resolve(output, 'win-unpacked')}`,
    `${define}INSTALLER=${installer}`, resolve(__dirname, 'windows-installer.nsi'),
  ], { stdio: 'inherit' });
}

main().catch(error => { console.error(error); process.exitCode = 1; });
