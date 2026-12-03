#!/usr/bin/env node
'use strict';
// Offline install from frozen package bytes, never registry-time downloads.
const fs = require('node:fs');
const crypto = require('node:crypto');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const root = __dirname;
const assets = path.join(root, 'assets');
const manifest = JSON.parse(fs.readFileSync(path.join(assets, 'preview-manifest.json'), 'utf8'));
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
if (!/^[0-9a-f]{40}$/.test(manifest.source_sha) ||
    manifest.builder_revision !== manifest.source_sha ||
    manifest.harness_revision !== manifest.source_sha) {
  throw new Error('preview builder/source/harness mismatch');
}
if (pkg.version !== manifest.version || pkg.private !== true) {
  throw new Error('preview package identity mismatch');
}
for (const [name, expected] of Object.entries(manifest.assets)) {
  if (!/^[a-zA-Z0-9_.-]+$/.test(name)) throw new Error('invalid asset name');
  const file = path.join(assets, name);
  if (!fs.lstatSync(file).isFile()) throw new Error('asset is not a regular file');
  const actual = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  if (actual !== expected) throw new Error('preview package checksum mismatch');
}
const install = path.join(root, 'installed');
let command;
let args;
if (process.platform === 'win32' && process.arch === 'x64') {
  command = 'powershell.exe';
  args = ['-NoProfile', '-File', path.join(assets, 'install.ps1'), '-Channel', 'python',
    '-Version', pkg.version, '-Source', assets, '-InstallDir', install, '-Yes'];
} else if ((process.platform === 'linux' && ['x64', 'arm64'].includes(process.arch)) ||
           (process.platform === 'darwin' && process.arch === 'arm64')) {
  command = 'sh';
  args = [path.join(assets, 'install.sh'), '--channel', 'python', '--ref', pkg.version,
    '--source', assets, '--install-dir', install, '--bin-dir', path.join(root, 'preview-bin'), '--yes'];
} else {
  throw new Error('unsupported preview platform/architecture');
}
const result = spawnSync(command, args, {stdio: 'inherit'});
if (result.error) throw result.error;
if (result.status !== 0) throw new Error('offline preview installation failed');
