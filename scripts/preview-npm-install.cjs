#!/usr/bin/env node
'use strict';
// Run BEFORE npm can replace a same-name stable package. Separate prefix only.
const fs = require('node:fs');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const [prefixArg, sha] = process.argv.slice(2);
if (!prefixArg || !/^[a-f0-9]{40}$/.test(sha || '')) {
  throw new Error('usage: node preview-npm-install.cjs NEW_PREVIEW_PREFIX PACKAGING_SHA');
}
const prefix = path.resolve(prefixArg);
// A new directory is required: cannot accidentally replace any stable npm root.
fs.mkdirSync(prefix, {recursive: false});
const args = ['install', '--global', '--ignore-scripts=false', '--prefix', prefix,
  // Copy Git preparation packages: npm can otherwise link this global prefix
  // to its temporary cache clone, which is deleted before the final lifecycle.
  '--install-links=true',
  `git+https://github.com/GSA-TTS/agentic-coding-quickstart.git#${sha}`];
let command = 'npm';
let commandArgs = args;
if (process.platform === 'win32') {
  const npmCli = path.join(path.dirname(process.execPath), 'node_modules', 'npm', 'bin', 'npm-cli.js');
  if (!fs.statSync(npmCli).isFile()) throw new Error('Node installation must provide npm-cli.js');
  command = process.execPath;
  commandArgs = [npmCli, ...args];
}
const result = spawnSync(command, commandArgs, {stdio: 'inherit', shell: false});
if (result.error) throw result.error;
if (result.status !== 0) throw new Error('preview installation failed; preserve prefix for inspection');
