---
title: "M1 Size Exception Proposal"
description: "Measured migration size-limit findings and the maintainer-approved, time-boxed M1 exception"
status: canonical
tier: 2
last_updated: "2026-12-01"
related_files: ["CONTRIBUTING.md", "docs/M1-ASSEMBLY-REVIEW.md"]
---

# M1 Size Exception Proposal

**APPROVED — time-boxed exception for the M1 integration only (maintainer decision, 2026-12-01).**

The maintainer approved retaining the measured files and functions below for this
delivery only. The exception does not cover future growth, other changes, or any
unit not listed. Reduction of the oversized Python modules and functions is
deferred until the dependent stacked work (credential refresh and the Python
uninstall companion) has landed, so that no stacked change is rebased twice; it
is tracked as follow-up work in the project issue tracker. The large legacy Bash
files are not part of that follow-up unless separately approved.

## Decision recorded

Allow the measured M1 integration files/functions below to retain their current
boundaries for this delivery only. Splitting lifecycle, locking, platform and
packaging modules during acceptance would expand the behavioral review surface
without addressing the trigger-coverage or vector-isolation defects. Existing
offline regressions and independent review provide bounded evidence, not proof
of native qualification. Future growth is not covered.

The existing installer exception covers only `install.sh` and `install.ps1`;
those are listed for completeness, not silently extended to other modules.
Alternatives are reducing the measured units now (larger review scope) or
withholding integration until explicit scoped remediation is approved.
Large units remain harder to navigate, test and review even if an exception is
approved. No architecture decision or blanket standards waiver is asserted.

## Measurement

Compared working candidate contents against the merge base of fetched
`origin/main` and the migration head: `a9267a4f1b55aa208b8dfe2cef7fb10df16e1287`.
Files are new/changed tracked text files, counted as physical lines including
blanks/comments. Vendored submodule contents and binary fixtures are excluded.
Existing unchanged oversized functions are not listed. Functions use inclusive
definition-to-end spans: Python AST, and Tree-sitter Bash/JavaScript/PowerShell
definition nodes. Python AST content and other languages' definition bytes
identify new/changed functions against the base. Anonymous JavaScript functions
use their starting line as the label. Bats `@test` blocks are tests, not named
shell functions. YAML jobs, heredoc top-level programs and data files have no
function count. Counts describe size, not complexity, and are not a standards pass.
For parser recovery in legacy Bash files, omitted column-zero named definitions
are measured through their column-zero closing brace and compared against base.

## Files over 400 lines

| File | Candidate lines | Base lines (0 = new) |
|---|---:|---:|
| `.github/workflows/bash32-compat.yml` | 594 | 527 |
| `.github/workflows/build-assets.yml` | 419 | 0 |
| `.github/workflows/windows.yml` | 483 | 0 |
| `AGENTS.md` | 730 | 717 |
| `CONTRIBUTING.md` | 642 | 604 |
| `acq` | 2395 | 1984 |
| `acq.backends/common.sh` | 8009 | 6206 |
| `acq.backends/kit-translate.sh` | 2145 | 1736 |
| `acq.backends/msb.sh` | 7677 | 6579 |
| `acq.backends/progress.sh` | 669 | 280 |
| `acq.backends/prompt.sh` | 509 | 444 |
| `acq.backends/sbx.sh` | 2583 | 2406 |
| `acq.backends/secret-store.sh` | 1148 | 1091 |
| `acq.ps1` | 409 | 116 |
| `docs/BACKEND_GUIDE.md` | 1492 | 1346 |
| `docs/CONCEPTS.md` | 462 | 443 |
| `docs/KNOWN_FAILURE_MODES.md` | 5582 | 3361 |
| `docs/adr/0011-msb-backend-and-neutral-kits.md` | 538 | 531 |
| `docs/adr/0021-msb-host-ssh-agent-forwarding-via-vsock.md` | 525 | 467 |
| `docs/explorations/acq-design.md` | 962 | 962 |
| `docs/howto/acq.md` | 1032 | 757 |
| `docs/howto/qualification.md` | 589 | 0 |
| `install.ps1` | 1747 | 764 |
| `install.sh` | 2607 | 1372 |
| `py-acq/README.md` | 945 | 0 |
| `py-acq/requirements-quality.txt` | 521 | 0 |
| `py-acq/src/acq_py/_stub_msb.py` | 601 | 0 |
| `py-acq/src/acq_py/_stub_sbx.py` | 824 | 0 |
| `py-acq/src/acq_py/backends.py` | 404 | 0 |
| `py-acq/src/acq_py/cli.py` | 1264 | 0 |
| `py-acq/src/acq_py/commands/common.py` | 1031 | 0 |
| `py-acq/src/acq_py/commands/configure.py` | 646 | 0 |
| `py-acq/src/acq_py/commands/creds.py` | 864 | 0 |
| `py-acq/src/acq_py/commands/kit.py` | 566 | 0 |
| `py-acq/src/acq_py/commands/lifecycle.py` | 2578 | 0 |
| `py-acq/src/acq_py/commands/secret.py` | 666 | 0 |
| `py-acq/src/acq_py/commands/session.py` | 551 | 0 |
| `py-acq/src/acq_py/config.py` | 680 | 0 |
| `py-acq/src/acq_py/kit_fetch.py` | 787 | 0 |
| `py-acq/src/acq_py/kit_msb.py` | 930 | 0 |
| `py-acq/src/acq_py/kit_sbx.py` | 1105 | 0 |
| `py-acq/src/acq_py/kitbundle/opencode/files/home/opencode-config/render-provider-config.mjs` | 847 | 0 |
| `py-acq/src/acq_py/kits.py` | 1210 | 0 |
| `py-acq/src/acq_py/kitspec.py` | 1558 | 0 |
| `py-acq/src/acq_py/legacy_bash.py` | 508 | 0 |
| `py-acq/src/acq_py/lock.py` | 979 | 0 |
| `py-acq/src/acq_py/migration.py` | 759 | 0 |
| `py-acq/src/acq_py/msb.py` | 2295 | 0 |
| `py-acq/src/acq_py/msb_clone.py` | 1076 | 0 |
| `py-acq/src/acq_py/provider_creds.py` | 538 | 0 |
| `py-acq/src/acq_py/provider_input.py` | 844 | 0 |
| `py-acq/src/acq_py/publish.py` | 803 | 0 |
| `py-acq/src/acq_py/sbx.py` | 1630 | 0 |
| `py-acq/src/acq_py/secretstore.py` | 926 | 0 |
| `py-acq/src/acq_py/ssh_agent.py` | 887 | 0 |
| `py-acq/tests/test_clone_mode.py` | 1712 | 0 |
| `py-acq/tests/test_config.py` | 1211 | 0 |
| `py-acq/tests/test_configure.py` | 827 | 0 |
| `py-acq/tests/test_create_config_settings.py` | 680 | 0 |
| `py-acq/tests/test_error_boundary.py` | 471 | 0 |
| `py-acq/tests/test_install.py` | 577 | 0 |
| `py-acq/tests/test_kit_fetch.py` | 720 | 0 |
| `py-acq/tests/test_kit_msb.py` | 1231 | 0 |
| `py-acq/tests/test_kit_sbx.py` | 1219 | 0 |
| `py-acq/tests/test_kits.py` | 1117 | 0 |
| `py-acq/tests/test_kitspec.py` | 1360 | 0 |
| `py-acq/tests/test_legacy_bash.py` | 782 | 0 |
| `py-acq/tests/test_lifecycle.py` | 635 | 0 |
| `py-acq/tests/test_lifecycle_correctness.py` | 1051 | 0 |
| `py-acq/tests/test_migration.py` | 552 | 0 |
| `py-acq/tests/test_msb_egress.py` | 462 | 0 |
| `py-acq/tests/test_msb_options.py` | 454 | 0 |
| `py-acq/tests/test_msb_secrets.py` | 1068 | 0 |
| `py-acq/tests/test_preview_install.py` | 557 | 0 |
| `py-acq/tests/test_provider_creds.py` | 803 | 0 |
| `py-acq/tests/test_provider_input.py` | 996 | 0 |
| `py-acq/tests/test_publish.py` | 932 | 0 |
| `py-acq/tests/test_qualification.py` | 611 | 0 |
| `py-acq/tests/test_qualification_gate.py` | 1037 | 0 |
| `py-acq/tests/test_qualification_host.py` | 1058 | 0 |
| `py-acq/tests/test_qualify_backend_cell.py` | 1430 | 0 |
| `py-acq/tests/test_rotation.py` | 968 | 0 |
| `py-acq/tests/test_sbx.py` | 1007 | 0 |
| `py-acq/tests/test_secret.py` | 773 | 0 |
| `py-acq/tests/test_secretstore.py` | 543 | 0 |
| `py-acq/tests/test_secretstore_bash.py` | 404 | 0 |
| `py-acq/tests/test_session_fidelity.py` | 933 | 0 |
| `py-acq/tests/test_ssh_agent_forward.py` | 1301 | 0 |
| `py-acq/tests/test_start_restart.py` | 835 | 0 |
| `py-acq/tests/test_userdirs.py` | 523 | 0 |
| `py-acq/tests/test_windows_launchers.py` | 650 | 0 |
| `py-acq/tests/vector_engine.py` | 404 | 0 |
| `qualification/host.py` | 523 | 0 |
| `scripts/qualify-backend-cell` | 1137 | 0 |
| `scripts/run-vectors` | 435 | 0 |
| `scripts/test-acq-lib.sh` | 951 | 911 |
| `scripts/verify-backends` | 1693 | 1677 |
| `scripts/verify-msb-pin` | 688 | 652 |
| `test/bats/05-install.bats` | 1191 | 809 |
| `test/bats/06-windows-install.bats` | 448 | 338 |
| `test/bats/100-kit-translate.bats` | 734 | 473 |
| `test/bats/102-kit-fetch-reuse.bats` | 414 | 371 |
| `test/bats/115-ssh-agent-forward.bats` | 1304 | 888 |
| `test/bats/116-clone-option.bats` | 1269 | 538 |
| `test/bats/117-msys-path-forms.bats` | 424 | 257 |
| `test/bats/120-workspace-preflight.bats` | 596 | 201 |
| `test/bats/130-progress.bats` | 635 | 106 |
| `test/bats/135-configure.bats` | 650 | 430 |
| `test/bats/147-provider-input-projection.bats` | 3004 | 1663 |
| `test/bats/148-provider-credential-bindings.bats` | 894 | 893 |
| `test/bats/149-kit-source.bats` | 791 | 622 |
| `test/bats/152-bash32-runner.bats` | 454 | 398 |
| `test/bats/40-secret-set.bats` | 438 | 308 |
| `test/bats/45-secret-store-unit.bats` | 575 | 428 |
| `test/bats/46-userdirs.bats` | 886 | 0 |
| `test/bats/71-msb-provision-secrets.bats` | 450 | 262 |
| `test/bats/84-msb-ro-mount-qualification.bats` | 582 | 562 |
| `test/bats/90-sbx-startup-kit.bats` | 875 | 875 |
| `test/vectors/manifest.json` | 656 | 0 |

## New/changed functions over 50 lines

Each entry is `function: inclusive lines`, grouped by file.

- `acq`: `_acq_exec_python: 61`; `_acq_kit_fetch_start: 66`; `_acq_early_legacy_target_check: 70`.
- `acq.backends/common.sh`: `_build_kit_list: 60`; `acq_host_socket_forwards: 90`; `_acq_config_read_field: 51`; `acq_kit_source_set: 51`; `acq_provider_facts_json_fields: 63`; `_acq_provider_input_python: 84`; `acq_provider_input_prepare: 74`; `acq_provider_input_lock_acquire: 74`; `_acq_provider_input_snapshot: 78`; `github_scope_sandbox: 87`; `advise_github_scope: 51`; `acq_print_doctor: 97`; `acq_configure: 120`; `_acq_config_lock_acquire: 56`.
- `acq.backends/kit-translate.sh`: `kit_translate_fetch: 109`; `kit_spec_files: 72`; `kit_translate_to_sbx: 124`; `_kit_sbx_emit_setup: 61`; `kit_validate: 316`.
- `acq.backends/msb.sh`: `_acq_msb_bind_secrets_into: 110`; `_acq_msb_apply_kit_dir: 139`; `_acq_msb_upstream_ca_flags_into: 99`; `_acq_backend_provision_unlocked: 856`; `_acq_msb_vsock_flags_into: 80`; `_acq_msb_ssh_agent_link_refresh: 51`; `_acq_msb_start_ssh_agent_bridge: 53`; `_acq_msb_ensure_ssh_agent_forward: 58`; `acq_backend_ensure_kits_applied: 72`; `acq_backend_secret_rm: 53`.
- `acq.backends/progress.sh`: `acq_spin_start: 94`.
- `acq.backends/prompt.sh`: `acq_prompt_multiselect: 166`.
- `acq.backends/sbx.sh`: `_acq_sbx_translate_kit: 71`; `_acq_backend_provision_unlocked: 268`; `acq_backend_ensure_kits_applied: 206`; `acq_backend_secret_set: 354`; `acq_backend_secret_propagate: 89`; `acq_backend_secret_rm: 136`; `acq_backend_rotate_key: 104`.
- `acq.backends/secret-store.sh`: `acq_secret_store: 63`.
- `install.ps1`: `Invoke-StableBashInstall: 767`; `Install-AcqZip: 287`; `Remove-PreviewShimByHandle: 59`.
- `install.sh`: `stable_bash_install: 1375`.
- `py-acq/src/acq_py/_stub_msb.py`: `main: 235`.
- `py-acq/src/acq_py/_stub_sbx.py`: `main: 193`.
- `py-acq/src/acq_py/backends.py`: `check_version: 53`.
- `py-acq/src/acq_py/cli.py`: `build_parser: 205`; `_legacy_targets_pre_step: 57`; `_main: 69`; `_dispatch: 211`.
- `py-acq/src/acq_py/commands/creds.py`: `_set_locked: 52`; `_remove_credential: 51`.
- `py-acq/src/acq_py/commands/kit.py`: `run_kit_update: 52`; `run_kit_source_rm: 62`.
- `py-acq/src/acq_py/commands/lifecycle.py`: `_new_sbx_sandbox: 70`; `_create_sandbox: 55`; `_create_guest: 54`; `run_recreate: 65`; `_recreate_msb: 68`; `_run_prepare_locked: 69`; `_run_run: 76`; `_rm_locked: 56`.
- `py-acq/src/acq_py/commands/secret.py`: `run_secret_import: 65`.
- `py-acq/src/acq_py/commands/session.py`: `run_attach: 56`; `run_cp: 66`; `_publish_ports: 56`.
- `py-acq/src/acq_py/config.py`: `_migrate_config_locked: 53`.
- `py-acq/src/acq_py/kit_sbx.py`: `_publish: 51`.
- `py-acq/src/acq_py/kitbundle/opencode/files/home/opencode-config/render-provider-config.mjs`: `stripJsonc: 51`; `parseJsonc: 51`; `renderProviderConfig: 83`; `mergeManagedConfig: 123`; `readEmbeddedState: 76`.
- `py-acq/src/acq_py/kits.py`: `validate_kit: 86`.
- `py-acq/src/acq_py/kitspec.py`: `select_kits: 54`.
- `py-acq/src/acq_py/lock.py`: `exclusive_lock: 62`.
- `py-acq/src/acq_py/migration.py`: `migrate_tree: 55`.
- `py-acq/src/acq_py/msb.py`: `create: 97`; `ports: 67`; `_refeed: 51`; `secret_unbind: 56`.
- `py-acq/src/acq_py/publish.py`: `create_port_flags: 51`.
- `py-acq/src/acq_py/sbx.py`: `create: 57`; `secret_rm: 52`.
- `py-acq/src/acq_py/state.py`: `record_write: 56`.
- `py-acq/tests/conftest.py`: `isolate_user_dirs: 59`.
- `py-acq/tests/test_cli.py`: `test_every_known_command_has_a_dispatch_arm_into_a_command_module: 79`.
- `py-acq/tests/test_qualification_gate.py`: `test_a_pr_cannot_carve_its_own_change_out_of_the_surface_or_rewrite_the_gate: 64`.
- `py-acq/tests/test_qualify_backend_cell.py`: `test_a_sigterm_that_lands_while_ctrl_c_is_still_unwinding_does_not_leave_the_step_running: 52`; `test_step_job_drives_the_job_object_api: 61`.
- `py-acq/tests/vector_engine.py`: `run_vector: 72`.
- `qualification/host.py`: `_run: 75`.
- `scripts/probe-msb-posthoc-ports`: `main: 82`.
- `scripts/run-vectors`: `_run_vector: 162`.
- `scripts/test-acq-lib.sh`: `acq_test_stub_provider_input_boundary: 71`; `make_stubs: 716`.
- `scripts/verify-backends`: `verify_backend: 307`; `_start_ephemeral_agent: 59`; `verify_agent_install: 97`.
- `scripts/verify-image-override`: `verify_sbx: 51`.
- `test/bats/102-kit-fetch-reuse.bats`: `setup: 55`.
- `test/bats/147-provider-input-projection.bats`: `_win_bin: 69`.
- `test/bats/84-msb-ro-mount-qualification.bats`: `_plant_canary_msb: 62`.
- `test/bats/create-signal.py`: `run_case: 95`.

**Inventory total:** 119 oversized new/changed files; 107 oversized new/changed functions in 45 files.
