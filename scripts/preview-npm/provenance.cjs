'use strict';
// No network: verify immutable trees from the approved route's local Git bundle.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
module.exports = function binding(manifest, root) {
  const source = manifest.source_sha;
  const builder = manifest.builder_revision;
  if (![source, builder].every(sha => typeof sha === 'string' && /^[0-9a-f]{40}$/.test(sha)) ||
      manifest.harness_revision !== source ||
      manifest.ledger_only_delta !== (source !== builder)) {
    throw new Error('preview builder/source/harness or ledger delta mismatch');
  }
  if (source === builder) return;
  const bundle = path.join(root, 'provenance.bundle');
  if (!fs.lstatSync(bundle).isFile()) throw new Error('builder history must be regular');
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'acq-preview-provenance-'));
  const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !key.startsWith('GIT_')));
  env.GIT_GRAFT_FILE = process.platform === 'win32' ? 'NUL' : '/dev/null';
  function git(...args) {
    const result = spawnSync('git', ['--no-replace-objects', '-C', repo, ...args],
      {env, encoding: 'utf8', timeout: 60000});
    if (result.error || result.status !== 0) throw new Error('cannot verify builder history');
    return result.stdout.replace(/\n$/, '');
  }
  try {
    git('init', '--bare', '-q');
    if (fs.existsSync(path.join(repo, 'info', 'grafts'))) throw new Error('legacy builder grafts');
    git('fetch', '--no-tags', bundle, `${builder}:refs/heads/builder`);
    if (git('rev-parse', '--is-shallow-repository') !== 'false') throw new Error('shallow builder history');
    git('merge-base', '--is-ancestor', source, builder);
    const ledger = 'docs/qualification-ledger.json';
    if (git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--ignore-submodules=none', '--name-only', '-z',
      source, builder, '--') !== ledger + '\0') throw new Error('non-ledger builder delta');
    for (const sha of [source, builder]) {
      if (!/^100644 blob [0-9a-f]{40}\tdocs\/qualification-ledger\.json$/.test(
        git('ls-tree', sha, '--', ledger))) throw new Error('invalid builder ledger type/mode');
    }
  } finally {
    fs.rmSync(repo, {recursive: true, force: true});
  }
};
