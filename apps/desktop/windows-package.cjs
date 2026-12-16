const { build, Platform, Arch } = require('electron-builder');
const { execFileSync, spawnSync } = require('node:child_process');
const { resolve } = require('node:path');
const { access, rm } = require('node:fs/promises');
const { version, build: config } = require('./package.json');

async function main() {
  const runtime = resolve(__dirname, process.argv[2] || 'runtime');
  const output = resolve(process.env.QSTUDIO_DESKTOP_OUTPUT || resolve(__dirname, 'dist-win'));
  const appDir = resolve(output, 'win-unpacked');
  await rm(appDir, {recursive: true, force: true, maxRetries: 3});
  await build({
    projectDir: __dirname,
    targets: Platform.WINDOWS.createTarget('dir', Arch.x64),
    config: {
      ...config,
      directories: { output },
      extraResources: process.platform === 'win32' ? [] : [{ from: runtime, to: 'runtime' }],
      win: { ...config.win, signAndEditExecutable: false },
    },
    publish: 'never',
  });
  if (process.platform === 'win32') {
    // Windows can briefly lock newly extracted native DLLs during inspection.
    // Robocopy retries those individual files without restarting the full build.
    const result = spawnSync('robocopy', [
      runtime, resolve(appDir, 'resources', 'runtime'), '/E', '/R:12', '/W:2',
      '/NFL', '/NDL', '/NJH', '/NJS', '/NP',
    ], { stdio: 'inherit' });
    if (result.error) throw result.error;
    if (result.status === null || result.status >= 8) {
      throw new Error(`Windows runtime copy failed (robocopy exit code ${result.status})`);
    }
  }
  await access(resolve(appDir, 'Q-Studio.exe'));
  await access(resolve(appDir, 'resources', 'runtime', 'python', 'python.exe'));
  const separator = process.platform === 'win32' ? '\\' : '/';
  const define = process.platform === 'win32' ? '/D' : '-D';
  const installer = resolve(output, `Q-Studio-${version}-windows-x64-setup.exe`);
  const compressor = process.env.QSTUDIO_NSIS_COMPRESSOR || 'lzma';
  if (!['lzma', 'zlib'].includes(compressor)) throw new Error('Unsupported installer compressor');
  execFileSync(process.env.MAKENSIS || 'makensis', [
    `${define}VERSION=${version}`, `${define}APP_FILES=${appDir}${separator}*`,
    `${define}INSTALLER=${installer}`, `${define}INSTALLER_COMPRESSOR=${compressor}`, resolve(__dirname, 'windows-installer.nsi'),
  ], { stdio: 'inherit' });
}

main().catch(error => { console.error(error); process.exitCode = 1; });
