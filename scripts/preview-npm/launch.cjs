#!/usr/bin/env node
'use strict';
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const root = path.join(__dirname, 'installed');
// Invoke the managed runtime directly on Windows; cmd.exe quoting is not needed.
const windows = process.platform === 'win32';
const command = windows ? path.join(root, 'py-acq/runtime/python.exe') : path.join(root, 'acq-python');
const args = windows ? ['-B', '-I', '-m', 'acq_py', ...process.argv.slice(2)] : process.argv.slice(2);
const result = spawnSync(command, args, {stdio: 'inherit'});
if (result.error) {
  console.error('acq-python: installed preview runtime unavailable');
  process.exit(1);
}
process.exit(result.status === null ? 1 : result.status);
