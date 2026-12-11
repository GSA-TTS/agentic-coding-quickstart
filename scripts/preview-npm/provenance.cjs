'use strict';
// Outer manifest/tarball verification is the pre-install guard's responsibility.
// This payload-only check is defense in depth, not an independent trust anchor.
module.exports = function binding(manifest) {
  const source = manifest.source_sha;
  const builder = manifest.builder_revision;
  if (![source, builder].every(sha => typeof sha === 'string' && /^[0-9a-f]{40}$/.test(sha)) ||
      manifest.harness_revision !== source ||
      manifest.ledger_only_delta !== (source !== builder)) {
    throw new Error('preview builder/source/harness or ledger delta mismatch');
  }
};
