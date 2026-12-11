#!/usr/bin/env node
'use strict';
// Independently authenticate this guard and the manifest digest before execution.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const zlib = require('node:zlib');
const {spawnSync} = require('node:child_process');
const [prefixArg, tarballArg, manifestArg, authorizedDigest, mode] = process.argv.slice(2);
const repository = 'GSA-TTS/agentic-coding-quickstart';
const packageName = '@gsa-tts/agentic-coding-quickstart';
function digest(bytes) { return crypto.createHash('sha256').update(bytes).digest('hex'); }
function regular(file) {
  if (!fs.lstatSync(file).isFile()) throw new Error('expected regular input file');
  return fs.readFileSync(file);
}
function run(command, args, options = {}) {
  const result = spawnSync(command, args, {shell: false, timeout: 120000, ...options});
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`${command} verification/installation failed`);
  return result;
}
function packageIdentity(bytes) {
  // Inspect without npm (and therefore without any lifecycle or prepare script).
  const tar = zlib.gunzipSync(bytes, {maxOutputLength: 1024 * 1024 * 1024});
  let pkg;
  for (let offset = 0; offset + 512 <= tar.length;) {
    const header = tar.subarray(offset, offset + 512);
    if (header.every(byte => byte === 0)) break;
    const name = header.subarray(0, 100).toString().split('\0')[0];
    const sizeText = header.subarray(124, 136).toString().replace(/\0/g, '').trim();
    if (!/^[0-7]+$/.test(sizeText)) throw new Error('invalid tar size');
    const size = parseInt(sizeText, 8);
    const type = header[156];
    if (!name.startsWith('package/') || name.split('/').includes('..') ||
        name.includes('\\') || ![0, 48, 53].includes(type) ||
        offset + 512 + size > tar.length) throw new Error('unsafe tar member');
    if (name === 'package/package.json') {
      if (pkg || ![0, 48].includes(type) || size > 1024 * 1024) throw new Error('invalid package.json');
      pkg = JSON.parse(tar.subarray(offset + 512, offset + 512 + size));
    }
    offset += 512 + Math.ceil(size / 512) * 512;
  }
  return pkg;
}
if (!prefixArg || !tarballArg || !manifestArg || !/^[a-f0-9]{64}$/.test(authorizedDigest || '') ||
    (mode && mode !== '--digest-only')) {
  throw new Error('usage: node preview-npm-install.cjs NEW_PREFIX TARBALL MANIFEST AUTHORIZED_MANIFEST_SHA256 [--digest-only]');
}
const manifestBytes = regular(manifestArg);
if (digest(manifestBytes) !== authorizedDigest) throw new Error('unauthorized manifest digest');
const manifest = JSON.parse(manifestBytes);
if (manifest.schema !== 1 || manifest.fixture !== false ||
    !/^5\.0\.0-rc\.[1-9][0-9]*$/.test(manifest.version) ||
    !/^[a-f0-9]{40}$/.test(manifest.source_sha || '') ||
    !/^[a-f0-9]{40}$/.test(manifest.builder_revision || '') ||
    manifest.harness_revision !== manifest.source_sha ||
    manifest.ledger_only_delta !== (manifest.source_sha !== manifest.builder_revision) ||
    manifest.npm?.name !== packageName || manifest.npm.version !== manifest.version ||
    manifest.npm.tarball !== `acq-python-preview-${manifest.version}.tgz`) {
  throw new Error('manifest package identity mismatch');
}
const bytes = regular(tarballArg);
const expected = manifest.assets[manifest.npm.tarball];
if (!/^[a-f0-9]{64}$/.test(expected || '') || digest(bytes) !== expected) {
  throw new Error('tarball digest mismatch');
}
const pkg = packageIdentity(bytes);
if (pkg?.name !== packageName || pkg.version !== manifest.version || pkg.private !== true ||
    JSON.stringify(pkg.bin) !== JSON.stringify({'acq-python': 'launch.cjs'}) ||
    pkg.dependencies || pkg.optionalDependencies) throw new Error('tarball package identity mismatch');
const prefix = path.resolve(prefixArg);
// Exclusive creation refuses the stable root, even if empty; no npm has run yet.
fs.mkdirSync(prefix, {recursive: false});
const verified = path.join(prefix, '.acq-preview-verified.tgz');
fs.writeFileSync(verified, bytes, {flag: 'wx', mode: 0o600});
const verifiedManifest = path.join(prefix, '.acq-preview-manifest.json');
fs.writeFileSync(verifiedManifest, manifestBytes, {flag: 'wx', mode: 0o600});
if (mode === '--digest-only') {
  console.error('OFFLINE DIGEST-ONLY: no supplier attestation verified; independently trusted digest required.');
} else {
  for (const subject of [verifiedManifest, verified]) {
    run('gh', ['attestation', 'verify', subject, '--repo', repository,
      '--signer-workflow', `${repository}/.github/workflows/python-preview.yml`,
      '--source-ref', 'refs/heads/main', '--source-digest', manifest.builder_revision,
      '--deny-self-hosted-runners'], {stdio: 'inherit'});
  }
}
// Record ownership before npm writes anything; retain failed prefixes for inspection.
fs.writeFileSync(path.join(prefix, '.acq-preview-owner.json'), JSON.stringify({
  package: packageName, version: manifest.version, source_sha: manifest.source_sha,
  manifest_sha256: authorizedDigest, tarball_sha256: expected, prefix,
  verification: mode === '--digest-only' ? 'digest-only' : 'github-attestation',
}), {flag: 'wx', mode: 0o600});
const args = ['install', '--global', '--prefix', prefix, '--ignore-scripts=false',
  '--offline', '--no-audit', '--no-fund', verified];
if (process.platform === 'win32') {
  const npmCli = path.join(path.dirname(process.execPath), 'node_modules', 'npm', 'bin', 'npm-cli.js');
  regular(npmCli);
  run(process.execPath, [npmCli, ...args], {stdio: 'inherit'});
} else {
  run('npm', args, {stdio: 'inherit'});
}
