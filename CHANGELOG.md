# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [4.4.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v4.3.0...v4.4.0) (2027-01-02)


### Features

* **acq:** accept list, remove and copy as plain names ([#885](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/885)) ([50a0e66](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/50a0e667f2acb1573edaee1b4479373536f5166e))
* **models:** add supervised sdk preparation transport for guest refresh ([#775](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/775)) ([f02cdbb](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/f02cdbbc0c7dab29f39c46abc065036146800d6d))
* **models:** gate guest sessions on fresh model preparation (WIP handoff) ([#731](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/731)) ([28db88b](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/28db88b157c5582fa515b15e9b658b38d94bc535))
* **qualify:** run the read-only-mount canary in the Windows cell ([#808](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/808)) ([5dce4e5](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5dce4e5c22594fe325a686fc156dcf74bbadf1f3))
* **release:** add the manual python preview publisher ([#780](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/780)) ([602456a](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/602456ae6f0b4d07834d4d067a7611fe1c4145b5))
* **release:** confirm host reports and add a scripted Stage C approval ([#832](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/832)) ([e036341](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/e036341174bc42879d18fc556645656da6dac67f))
* **sdk:** bundle and select verified preparation runtime ([#850](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/850)) ([37cabd8](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/37cabd8603e5c1ae4d785642de4bfc5c810c091b))
* **uninstall:** preserve removal across the python migration ([#713](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/713)) ([901025c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/901025c01b1a76d1056aa0527abaebf32999edbb))


### Bug Fixes

* **doctor:** do not wait for an answer without a terminal ([#886](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/886)) ([982d648](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/982d648099349fb6c75e5328e9cdcfe90d09fd07))
* **hooks:** run the full suite when a commit deletes or renames a relevant file ([#818](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/818)) ([132e895](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/132e89524873e3e8c7d12b5e01ee76891f627c06))
* **installer:** activate verified preview versions without overwriting ([#875](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/875)) ([db6dd51](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/db6dd51bb69fd6ea6415bf738a88d47c65c5979e))
* **installer:** validate machine-readable attestation results ([#859](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/859)) ([4f41738](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/4f41738b6e496fcb42d94ff8f8698c673a1e484a))
* **installer:** validate structured windows attestation results ([#872](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/872)) ([9106dcf](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/9106dcffdd918f659395c25a097dc55601e57260))
* **lifecycle:** preserve metadata when inventory fails ([#873](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/873)) ([2b61a55](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/2b61a5595e9d0363f1f44688f7d1d11fabebfa0e))
* **migration:** retain pending imports and bind authority admission ([#874](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/874)) ([b50af30](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/b50af30189d340800460d5e83a4301e325f94055))
* **qualify:** let the read-only-mount canary reach msb from Git Bash on Windows ([#805](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/805)) ([ad8a9d7](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ad8a9d73ddb5791aaa846a829029662bfd85c2d8))
* **release:** preserve truthful host cleanup and inference reports ([#837](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/837)) ([e386b57](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/e386b575f2a1637155da5637f122d5b35ffff13c))
* **session:** refuse unsupported interactive requests before effects ([#877](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/877)) ([3ad6f0c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3ad6f0cc94070f59f7e21a56588e727822139e48))

## [4.3.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v4.2.1...v4.3.0) (2026-12-10)


### Features

* **acq:** add opt-in Python preview and cross-platform verification ([#697](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/697)) ([bc3caca](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/bc3cacaa1bab143ee41a8f7c7d83670f8e6a5339))
* **configure:** add local kit collection toggles ([#774](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/774)) ([dfc9eeb](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/dfc9eebd003ffac5f0d13894bd9806bfadf07a64))
* **models:** add fresh preparation protocol consumer ([#727](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/727)) ([739319d](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/739319dad152cf549205485ce3b3b11e88fb6792))
* **models:** add isolated python sdk transport and context loader spikes ([#730](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/730)) ([597bff2](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/597bff2fc12ba35ce8ddb605b9920d40cfcb7fe0))
* **models:** package pinned provider preparation validator ([#728](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/728)) ([342103a](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/342103af6f4efe73fc4e672c48a236b0fa330f22))
* **msb:** record credential revisions and applied bindings ([#726](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/726)) ([483649f](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/483649f90368a0d265490aa547d2fee6d20c71cb))
* **qualification:** introduce base-branch evaluator for review ([#699](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/699)) ([fd104b5](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/fd104b51ef91aa12e3b09d365ded5fdeac0014d0))
* **test:** add local bash 3.2 test runner ([#653](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/653)) ([3b0faa8](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3b0faa8f0d3114ec47029e612f9faff38ce167bb))
* **uninstall:** add guided offline acq and msb removal ([#712](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/712)) ([6cf3560](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/6cf3560a09744d12b302a915e0faa6d8b3e2e8bf))


### Bug Fixes

* **hooks:** run the offline suite for secret-terminal helper changes and split the harness ([#786](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/786)) ([5906910](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/59069101d262e3eea183aa4f95788c1c82e7afa8))
* **issues:** Make 'Which document?' input optional ([#794](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/794)) ([5e64939](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5e6493915651c7c6592b9c97ba4bb0816d12c4dd))
* **lint:** run markdown adapter tests in pre-commit and fix colored --count-only ([#718](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/718)) ([6c4526c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/6c4526cc79694cf26cccddf07ebd46caf8487aa1))
* **msb:** report secret update failures and allow scoped recovery ([#715](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/715)) ([27757e8](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/27757e82becf0ca91f3a25e7736a92f1813394b2))
* **qualify:** accept the cell oracle's credential names and keep the ledger LF ([#792](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/792)) ([6283b69](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/6283b694e9718297cacb4a058a243e2f261dc97f))
* **secrets:** hold terminal echo off throughout masked input ([#716](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/716)) ([be16185](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/be161852652673c2aee0f6032a64124be919f96a))
* **test:** harden portable offline test integrity ([#694](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/694)) ([f2e1276](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/f2e1276807a3d9fc72c631643c6366a45b2a0ca6))
* **test:** isolate git fixtures from hook-exported GIT_* state ([#596](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/596)) ([cabea7e](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/cabea7e383e2b2b27fbc8166b5156c49573d8e7f))
* **test:** keep shared kit fixture identities stable ([#721](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/721)) ([8564621](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/85646219af5457010d65d01fb7b8e666f8bf33ba))

## [4.2.1](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v4.2.0...v4.2.1) (2026-11-05)


### Bug Fixes

* **release:** build windows validator runtime zip without zip binary ([#681](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/681)) ([6a3557a](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/6a3557a2f44ece53c109d708fc74263b0b99afc6))

## [4.2.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v4.1.1...v4.2.0) (2026-11-05)


### Features

* **acq:** project provider inputs read-only ([#608](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/608)) ([bd11c77](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/bd11c77f81673c1f7fb0a574c38e7cbb54fbd341))
* **sbx:** trust host state for built-in kit heal; add MSB forged-marker and legacy-sandbox coverage ([#637](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/637)) ([ef24965](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ef2496532fdd6ff643b7d67d44b1701c35bd2d22))
* **scripts:** add summarize-bats-timing for bats TAP timings ([#652](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/652)) ([5bf9398](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5bf93982296576f5113422d9ff2fc17dda07c630))


### Bug Fixes

* **agents:** move the default OpenCode image to devenv-shell 2.1.0 ([#668](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/668)) ([dbd8a76](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/dbd8a7672cd99b4b3a85d7a89ec76e79f3810f3b))
* **common:** canonicalize macOS /var,/tmp,/etc aliases before O_NOFOLLOW traversal ([#622](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/622)) ([1135fcc](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/1135fcc7d77023a5e677164dc84740e7edae21a0))
* **install:** package provider validator runtime ([#619](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/619)) ([5192fa1](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5192fa1901215c9fd273219bb10d95861afdc492))
* **msb:** distinguish denied probe writes from writable mounts ([#670](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/670)) ([049931c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/049931c3028adc2899eec0646228a92f0fac2c14))
* **msb:** strip CR from jq output in acq ports (Windows) ([#663](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/663)) ([7ad6e56](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/7ad6e56d9202ee7f444b70b857c2e482fadc3fd4))
* **release:** use supported macOS wheelhouse runners ([#674](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/674)) ([9dbc9aa](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/9dbc9aa85f2310cbe01ed273d8b26e3e2d0b06b7))


### Performance Improvements

* **acq:** stop the kit-fetch guardian tick from delaying exit ([#664](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/664)) ([fe686ea](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/fe686ea7871bfc56f0290d5bebd4adb9fd01b17b))
* **kits:** reuse pinned fetches within one invocation ([#631](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/631)) ([b433a61](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/b433a616014bf56214645bf47d98779061a82bc9))
* **msb:** reduce foreground node kit invocation latency ([#616](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/616)) ([ec73abd](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ec73abd996086f16c3cce3562809f870198accb8))
* **test:** eliminate redundant bats fetches and waits ([#621](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/621)) ([dda5fe1](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/dda5fe17667ecc6e3f15d2924a7b303657f4aa9d))
* **test:** shorten hostport and cli-kits test tail ([#654](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/654)) ([a3acc7b](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/a3acc7bc94814a3002a4916fd8fcbe2ac61cf967))
* **test:** shorten port fixtures and parallelize shellcheck ([#624](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/624)) ([8eb3ff8](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/8eb3ff87fc52ac5e764b6b78ac2b99047ee6e452))

## [4.1.1](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v4.1.0...v4.1.1) (2026-10-22)


### Performance Improvements

* **msb:** reduce kit permission setup latency ([#614](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/614)) ([0415f5f](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/0415f5f62cc343bce6c287642bc80bd80a0cca61))

## [4.1.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v4.0.2...v4.1.0) (2026-10-22)


### Features

* **kits:** pin agentic-coding-patterns v1.15.0 ([#595](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/595)) ([1e9ef27](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/1e9ef2705adc1729abeb32b527e49f0e9bcf35b6))
* **kits:** pin agentic-coding-patterns v1.16.1 ([#609](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/609)) ([20d6bab](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/20d6babb969d5c3162e3f7238677a9ea1ad09856))
* **opencode:** use generic devenv base by default ([#584](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/584)) ([cefd6f2](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/cefd6f27d437bee69acd742e4b4e338138aa2a22))


### Bug Fixes

* **ci:** bump markdown-it to 14.3.3 and smol-toml to 1.9.0 overrides ([#599](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/599)) ([5ab74b8](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5ab74b8c46a164e58631f198589906ba82dfd0a7))
* **msb:** stop false "no ssh-agent route" warnings from grep sigpipe ([#598](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/598)) ([24c8493](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/24c8493dfeefb68cd183f057ee8ec411ed46ec35))
* **provider-facts:** preserve caller-visible assignments through wrapper subshell ([#603](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/603)) ([2361b11](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/2361b112e2c99b16312685a0cf5c21bf23065675))
* **provider-facts:** preserve unset caller IFS ([#605](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/605)) ([3fe3150](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3fe3150c18d85724f49feaea6b10e5b9adddfcc8))
* **rc.d:** list ~/.rc.d with command ls in the login bridge ([#588](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/588)) ([d7dbeb6](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/d7dbeb685e2515d6678c6b73cda31ea470875f68))
* **verify:** make provider backend verification fail closed ([#602](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/602)) ([f67041a](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/f67041a7e4396c9f9fc4214763c5837c514ff949))

## [4.0.2](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v4.0.1...v4.0.2) (2026-10-10)


### Bug Fixes

* **msb:** route ssh-agent forward through a managed symlink ([#564](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/564)) ([cd26a9f](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/cd26a9f3d47381c965c96bb1d23d75fa9152936b))

## [4.0.1](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v4.0.0...v4.0.1) (2026-10-06)

### Features

* **msb:** default to microsandbox 0.7.7 ([#553](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/553)) ([ccd1bcb](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ccd1bcbd7b4c7a47e2d3de297c93140d380c8a8e))


## [4.0.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v3.1.0...v4.0.0) (2026-10-06)


### ⚠ BREAKING CHANGES

* **kits:** acq no longer installs podman/OCI tooling by default. Users who need docker, docker compose, or rootless podman when the base image doesn't provide it must opt into the oci-engine kit with `acq configure`, `--kit`, or `ACQ_EXTRA_KITS`.
* **kits:** acq no longer performs native OpenCode npm fallback installation. OpenCode is supplied by the pinned opencode agent kit from agentic-coding-patterns v1.12.0, currently delivering OpenCode v2.0.22. If the kit is unavailable or invalid, acq fails closed instead of installing opencode-ai from npm.
* **kits:** existing acq sandboxes with adapter-installed podman are not migrated in place. Recreate affected sandboxes or add the oci-engine kit before relying on OCI behavior after stop/start.

### Features

* **acq:** choose the host port per sandbox, and let --publish pin it ([#526](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/526)) ([410f332](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/410f332074c5df830e2a6bff215679314aa7739f))
* **acq:** export ACQ_WORKSPACE and ACQ_CLONE into the guest on both backends ([#457](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/457)) ([e0b9a3b](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/e0b9a3b60d878080094264b407b03fb830c48c4e))
* **acq:** interactive `acq configure` UI for extra kits + token-scoping defaults ([#500](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/500)) ([13d9d3a](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/13d9d3a6f556345b332aa4f6d8d6f9d6c516f919))
* **network:** add workshop.cloud.gov to the balanced hosts ([#471](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/471)) ([a503287](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/a503287))
* **kits:** adopt pinned agent and capability kits ([#474](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/474)) ([6a67063](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/6a6706321bae66d6e3f8993afbb64eaf01cf8561))
* **secrets:** add Windows-native DPAPI secret backend ([#464](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/464)) ([907f404](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/907f4043d14d65e1b70fb62eef6b1d4d8dac4606))
* **windows:** add acq preview install path ([#463](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/463)) ([d6d76f4](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/d6d76f4407b83bcba38c764f364b6c1b64f174aa))


### Bug Fixes

* **acq:** use sandbox workspace for github scoping ([#476](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/476)) ([1610835](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/16108359f2b446ae672131cbe66c8bd68d6935ba))
* **ci:** bump js-yaml to 4.3.2 to clear a high-severity CPU-DoS advisory ([#454](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/454)) ([3217b49](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3217b498e8cf54a6eab08afceeffeec3e646d19b))
* **ci:** bump smol-toml to 1.7.1 to clear an infinite-loop DoS advisory ([#459](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/459)) ([c2291bf](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/c2291bf42da28145b0d67a2db3e9675b9e644e75))
* **ci:** centralize markdownlint coverage ([#548](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/548)) ([a27c31e](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/a27c31e3a98860a2ed329595e3da6d21d767d441))
* **ci:** pin markdownlint-cli2 once, clear GHSA-253c, unify file selection ([#527](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/527)) ([e712685](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/e7126850bc216b19a17d4f01001ef43fb9b150c7))
* **ci:** unblock unrelated PRs from the bash32 required-check deadlock ([#513](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/513)) ([187aa57](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/187aa57bd7294a3d04527805f3ee5a95017c0ed8))
* **install:** keep curl | sh stdin intact and tap msb formula first ([#462](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/462)) ([c808d74](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/c808d740d5a3553b4e51d7d41069242d1ed914b8))
* **install:** trust the microsandbox-acq dependency before brew install ([#534](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/534)) ([ffac0fa](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ffac0fa21e5dacef6df3cb0543938da078840d81))
* **msb:** correct copy-paste command in README ([#452](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/452)) ([83734f9](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/83734f9))
* **kits:** land collapsed kit stack implementation ([#549](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/549)) ([bcd5b9c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/bcd5b9cccc89ac56b327a1461c078f777e39e0f0))
* **msb:** allow Playwright browser downloads ([#477](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/477)) ([0c399c5](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/0c399c565b7217f8242de62ff1304d436c091d53))
* **msb:** block unsafe 0.7 migration versions ([#510](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/510)) ([3634046](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3634046a415f8fe5961767070c16fbadadf169f0))
* **msb:** carry every origin URL, keep the scratch private, fail closed on a copy miss ([#488](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/488)) ([babcd49](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/babcd49c14dd3080d0d2c04c3baa6c411262d1cc))
* **msb:** carry the source checkout's git identity into the --clone scratch ([#443](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/443)) ([320d784](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/320d784a78b63864e6a647c797b06849e7d3b87d))
* **msb:** follow the host resolvers and disable DNS rebind protection in the guest ([#444](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/444)) ([d2f4bdc](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/d2f4bdc7794d8b99319b37bd0a859e8aecfe6f4b))
* **msb:** point the --clone scratch's origin at the source checkout's remote ([#455](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/455)) ([7f48b94](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/7f48b949fd12ca8da65cc5a26eab02723e398103))
* **msb:** refresh ssh authorization for port publish ([#446](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/446)) ([72a6bd5](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/72a6bd5ca57877498b123bca24719ad99a8325d8))
* **msb:** session parity for exec/attach/shell (cwd, terminal identity, login shell) ([#427](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/427)) ([6261eda](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/6261eda7f8b5b0f0a4402bb27ea584467bb4abcb))
* **msb:** skip the recursive home chown when the image baked the agent user ([#432](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/432)) ([d8f66a4](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/d8f66a43d10a01ce8318194bb0c82518a69e1346))
* **msb:** thread the merged kit env onto kit lifecycle commands ([#519](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/519)) ([2248a92](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/2248a92c14c8c190728b220a7d1024e379ebd27a))
* **msb:** translate kit wildcard network rules ([#451](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/451)) ([e22bbc3](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/e22bbc37520dc4292a3290ab988e3ea2a34500b7))
* **msb:** verify post-hoc port forward listener ([#530](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/530)) ([8ca50e1](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/8ca50e17667cbbcfd4260aa6789d1d37e124f570))
* **msb:** warn on broadened kit wildcard rules ([#460](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/460)) ([6ded3ce](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/6ded3ce250f57a86c1bb46e898e2901a2af76bbb))
* **msb:** warn when ssh-agent route is missing ([#448](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/448)) ([3a767a4](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3a767a4bf7a3957cd0179d9dcb3c3d8943119e0b))
* **sbx:** emit valid setup.install shape for the git-identity mixin ([#492](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/492)) ([8e6160c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/8e6160c63acc35bd48d0a3844e133ea3ad52a464))
* **sbx:** raise the version floor to 0.39.0, where sbx create --env first exists ([#491](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/491)) ([30f9ecf](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/30f9ecfde587f3394d853b0c4616c9562baef5b3))
* **sbx:** wait for startup barrier before attach ([#512](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/512)) ([33c83c5](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/33c83c56eecd8705c1986233eb6e5aa5e23a6c0a))
* **secret:** reject multiline test secret values ([#447](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/447)) ([f2da950](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/f2da950ef3da1e81f7a1aed548578b972550e06a))
* **secrets:** propagate rotation across backends ([#509](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/509)) ([9641958](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/9641958f3fd4f0c2bd26bd453b29402d750da990))

## [3.1.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v3.0.0...v3.1.0) (2026-09-01)


### Features

* **acq:** make --clone a neutral option, emulated on msb via a managed host-side scratch clone ([#423](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/423)) ([7003608](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/70036087afbb00353cd6e2cbc6ee0dea423978db))


### Bug Fixes

* **install:** prefer package managers in auto mode ([#433](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/433)) ([831540d](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/831540d266a7a909d2043571c40b49f824ae22d8))
* **kits:** reject block-scalar environment[] values instead of mangling them ([#420](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/420)) ([02f8531](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/02f8531febeaca4e9d0840b222c5834cc9b63e96))
* **secret:** store macos secrets in keychain via stdin ([#436](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/436)) ([20ab8c7](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/20ab8c79389d5ce11e3894cd9529f30ef3a49dfa))

## [3.0.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v2.0.0...v3.0.0) (2026-08-31)


### ⚠ BREAKING CHANGES

* docs/QUICKSTART.md and docs/QUICKSTART_SBX.md have moved to docs/howto/acq.md and docs/howto/sbx.md. No redirect stubs are kept (this lands ahead of 3.0.0). External links to the old paths break.
* **acq:** on a host with both backends installed and no explicit selection, acq now resolves to msb instead of sbx.
* **acq:** opencode-web.sh is removed. Use the openchamber acq kit to run OpenCode in the browser.

### Features

* **acq:** add a neutral interactive-shell verb — acq shell NAME ([#399](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/399)) ([1862b05](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/1862b05b3b49aff80c76ce6b5595dc61aa98d1e8))
* **acq:** add backend-agnostic --image/ACQ_IMAGE base image override ([#358](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/358)) ([80ae257](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/80ae25722210c5ef85d2ce6edb7c25bb4c938a42))
* **acq:** add per-verb --help for all acq-owned subcommands ([#368](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/368)) ([90f2b4b](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/90f2b4b13f976368d2d437219aca10944a59d545))
* **acq:** default to msb backend and remove qsbx for 3.0.0 ([#266](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/266)) ([21f7901](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/21f7901d751d42777778378afce8cde1ea6678f9))
* **acq:** detect stale sandboxes + acq kit check|update ([#236](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/236)) ([#241](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/241)) ([f1693aa](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/f1693aa6e3c64f640bd84aab2e770c5e58184925))
* **acq:** fix subcommand dispatch hygiene and implement 'secret import' ([#283](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/283)) ([5ae27c6](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5ae27c682561e35e33d6f1002bcbb9dd79985413))
* **acq:** sand rough edges off first-run onboarding (PATH self-repair + auto host check) ([#281](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/281)) ([71698d7](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/71698d73bc572f67394ffd8a450a2f0651538ebd))
* **acq:** sbx↔msb backend parity, incl. live openchamber-on-msb (omnibus [#234](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/234)) ([#233](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/233)) ([32f9ae0](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/32f9ae0d5a4a70d35381732929766632cab7be35))
* **acq:** scope GitHub token per-sandbox to mounted repos ([#229](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/229)) ([b355706](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/b3557061434607cc0646447444faa0ba956c0f30))
* **install:** add auto-selecting curl|sh installer + streamline README ([#387](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/387)) ([4d67551](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/4d675519e2a0a2638eb84c1302a4ea267f7a2187))
* **install:** enable homebrew tap install ([#424](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/424)) ([5f04294](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5f042943a55b2be52ddae90e619cbd25f9daf51f))
* **kits:** add neutral volumes vocabulary (sbx v2 5.7 passthrough + msb parity) ([#357](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/357)) ([8029d2a](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/8029d2aec8220b6ed1b89d6be0b8e0d13ea32847))
* **kits:** synthesize chmod from hybrid/v1 mode fields into generated setup.install ([#390](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/390)) ([7a5cb3c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/7a5cb3ca23bb9891da2686a3da8163e580f3266b))
* **msb:** collapse gateway-DNS grant to allow@dns and re-verify git-HTTPS secret substitution vs msb 0.6.9 ([#318](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/318)) ([491c75c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/491c75c4a38e3eb7409c075979107802c1953985))
* **msb:** derive default sandbox-template image from agent token ([#409](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/409)) ([cc27fa2](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/cc27fa297daa65ce65fbb6a699eb06f04b4f706b))
* **msb:** diagnose+disambiguate msb egress failures (three signatures) ([#306](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/306)) ([7a6d371](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/7a6d371e20be6e5a58087114e0cd21a2c56af550))
* **msb:** ensure an OCI engine via rootless podman (+ verify-backends fixes, sbx 0.38 floor) ([#302](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/302)) ([8088dcc](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/8088dcca26cd75784769f4f4527393c08ea89851))
* **msb:** forward the host ssh-agent into the guest via --vsock ([#316](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/316)) ([e4e8317](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/e4e831769e872095bdf299084a10242f8a1090cb))
* **msb:** mirror the sbx `balanced` network policy as the msb default egress ([#295](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/295)) ([2c056cb](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/2c056cbed5abdef1f45ecb71ef26151e8bc7ac86))
* **msb:** neutral ACQ_NETWORK_TIER egress selector + deprecate ACQ_MSB_BALANCED_EGRESS ([#310](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/310)) ([2242af4](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/2242af464c91220e423d088a8f8c2ad535c7783d))
* **msb:** re-run kit startup on restart via acq start/restart ([#260](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/260)) ([7bbc999](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/7bbc9993437d0b6a9ae6af7125e2018c9046a40c))
* **msb:** stage kit startup commands as a create-time script ([#259](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/259)) ([3ff736b](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3ff736bc8f4fce620a1ccdbc2996f50af80e6545))
* **progress:** TTY-aware progress feedback during long acq run phases ([#290](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/290)) ([ab44206](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ab442060a78b74d122fd7ca9a38d26b1b6d3f9da))
* **sbx:** add actions=read scope to PAT URL ([#262](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/262)) ([fbaa291](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/fbaa29179b0ce70ecfdfcc2b0a9f993e101b5ddc))


### Bug Fixes

* **acq:** accurate git-identity guidance + workspace path pre-flight ([#216](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/216)) ([546cc93](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/546cc9321e9937b96db5b0101a5b647ec80875cf))
* **acq:** carry publishedPorts and quote allow hosts in kit-translate ([#221](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/221)) ([a36d783](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/a36d7835ca0f8fc384486345f2321c809a35fc30))
* **acq:** don't hang key rotation when sbx needs a login ([#211](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/211)) ([#212](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/212)) ([bb0544d](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/bb0544d8c081a4eaba0481a9305a2f4c7a991dff))
* **acq:** enumerate keychain-linux secrets in acq secret ls ([#258](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/258)) ([f4e1bb9](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/f4e1bb9c833f5e3c462c46b9587d8a2abd087c5f))
* **acq:** intercept --kit &lt;ref&gt; on run/create and translate it ([#223](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/223)) ([a86d151](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/a86d1517536307355ae24754b2057a72e2aa9324))
* **acq:** let secret rm remove any stored entry, not just built-ins ([#300](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/300)) ([#301](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/301)) ([ab506ed](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ab506ed6a4b792dcc04b55588443af37adcd4bbf))
* **acq:** make kit fetch non-interactive; never prompt for git creds ([#207](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/207)) ([#209](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/209)) ([b505336](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/b5053367a1f4996bfe036ec358ab5828bf0feb3f))
* **acq:** make USAi key rotation backend-neutral ([#218](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/218)) ([4a5f8e1](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/4a5f8e1b1a5ee816940178c9d6a85868fb6ae9f3))
* **acq:** persist --kit/extra refs and restore them on start/restart ([#328](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/328)) ([78ec68c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/78ec68c1e9f2a6b5707c66454290a114123d831e))
* **acq:** propagate host git identity to guest ([#429](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/429)) ([68a6e59](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/68a6e59ed0909ef861c6efea2ad4b7e94f6b6af5))
* **acq:** run fails closed on an unresolvable target instead of silent no-op ([#257](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/257)) ([c0b155c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/c0b155cb5679fc74b52e5114ada96a8414eed8ef))
* **acq:** run github-scope advisory before provision on fresh create ([#386](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/386)) ([c066206](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/c066206019b5414c2c9ffb090071ebc89e16269d))
* **acq:** store USAi key before sandbox create to end 200-vs-401 split ([#286](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/286)) ([c68ccb6](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/c68ccb6ed0c4af4b735cf7c99be2170023314928))
* Add -f to sbx rm command to cleanup rotation validation sandbox ([#268](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/268)) ([6a21e48](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/6a21e48047e5c0e59a600dbdaf572e2615f8fa1e))
* Avoid literal $MSB_ proxy token ([#324](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/324)) ([548e314](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/548e31483f6d64f07701b03fcc44cf58d76a4f03))
* **http-test:** Ensure the test can install git in alpine ([#325](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/325)) ([a11ece2](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/a11ece2cf67e87bfdebe8755eb5181b500f68420))
* **install:** handle shallow pinned updates ([#428](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/428)) ([2f2eb37](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/2f2eb3704421eada107d0816f81447d21cc04471))
* **kits:** mode validator dropped all kit files on mawk (interval regex) ([#380](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/380)) ([e46f055](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/e46f055438a089b85fe3ec0a1a5ce47e44090b83))
* **kits:** Pull in updated USAi kit with fixed opencode.jsonc config ([#391](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/391)) ([83e0354](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/83e03542e6f6c0488e310260cd5d4f556baacc13))
* **msb:** detect stale ssh-agent --vsock route after a host reboot ([#416](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/416)) ([3568212](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3568212b7fd99451b47ab24fff0ff683a0ccf271))
* **msb:** install/launch the agent + mount workspaces at their host path ([#230](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/230)) ([0d2bbd0](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/0d2bbd0e830154b412f928f655f20feafb9430ea))
* **msb:** persist kit environment[] and replay it on agent sessions ([#401](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/401)) ([bf89bce](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/bf89bcef55d87a44d97c2e54a7ebbe90f07939f1))
* **msb:** re-drive ssh-agent forward on running reattach ([#392](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/392)) ([ab84c4c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ab84c4c8633d79c72e06c4b940d24d52b644a640))
* **opencode-web:** background sbx exec command on host instead of opencode command inside sandbox ([#210](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/210)) ([0a2057e](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/0a2057e3355d4f1bd49703888eee4061ce61cc09))
* **opencode-web:** use serve command and drop per-run port publish ([#204](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/204)) ([5364ffb](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5364ffba405b2f2574747c9c55bee0c15cb38c93))
* **sbx:** correct lifecycle verbs — sbx has no 'start'/'restart' ([#285](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/285)) ([b69b5d1](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/b69b5d1fae36245789f2cab9b5cd7ee3070d4c49))
* **sbx:** make global secret-set bash-3.2-safe (empty-array under set -u) ([#309](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/309)) ([632a656](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/632a656ede0bddb9d3a4d9a7b3c70ebf2b2e3511))
* **sbx:** stop the every-attach re-attach heal-loop noise on sbx 0.38 ([#327](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/327)) ([24ceb43](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/24ceb436cd457069939549ac814eaaffe3d28c93))
* **secrets:** honor explicit --host for built-in services; unbreak rm -g on bash 3.2 ([#398](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/398)) ([d247a40](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/d247a40525554eb57fb2f240662ec5c9b488ceec)), closes [#384](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/384)
* **tests:** restore real failure detection in the bats suite + repair 56 latent test failures ([#393](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/393)) ([28325bf](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/28325bff98c16b18620a26af6d9df03a324e381a))


### Documentation

* rename QUICKSTART*.md to docs/howto/{acq,sbx}.md ([#361](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/361)) ([0ead93c](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/0ead93ce46e39b61ee1ee3a5f9184d70fec42b89))

## [2.0.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v1.0.1...v2.0.0) (2026-07-21)


### ⚠ BREAKING CHANGES

* **acq:** qsbx now requires sbx >= 0.35.0. sbx 0.35.x has no Linux/ARM64 build (deferred to 0.36.x), so Linux/ARM64 hosts cannot meet the floor until 0.36.x.

### Features

* **acq:** add msb backend and neutral hybrid/v1 kit translation ([#202](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/202)) ([f993250](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/f99325034ab803c2b5609c100ebc8bcc896c524f))
* **acq:** add pluggable-backend acq wrapper (sbx driver) and deprecate qsbx ([#201](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/201)) ([fbd57be](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/fbd57be188974510ebf30d856aa86f1e55d24218))


### Bug Fixes

* **sbx:** recover sandboxes with orphaned USAi placeholders ([#196](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/196)) ([58f58f9](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/58f58f9e64de63c70aa08565763312c7ef64af1a))

## [1.0.1](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v1.0.0...v1.0.1) (2026-07-08)


### Bug Fixes

* **sbx:** align qsbx docs/verify with v1.5.0 usai-provider global-config merge ([#194](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/194)) ([e1622f6](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/e1622f602d8d52279df57adf9c9c9cd7e6e1ee37))

## [1.0.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.11.0...v1.0.0) (2026-07-07)


### ⚠ BREAKING CHANGES

* **sbx:** the agentic-coding-playbook git submodule is removed. Existing clones should run `git submodule deinit -f agentic-coding-playbook` after pulling. The playbook is now delivered into sandboxes by the playbook kit, not the submodule.

### Features

* **sbx:** bump patterns kit ref to v1.5.0 release ([#193](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/193)) ([f6f57d5](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/f6f57d58c22e52343994139d32bcc3e838d26910))
* **sbx:** deliver USAi config and the playbook as sbx mixin kits ([#184](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/184)) ([88f121a](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/88f121acfacb67a53bc0baff5e0783d459da92ed))


### Bug Fixes

* **docs:** Remove duplicate &lt;details&gt; tag that breaks rendering of README ([#192](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/192)) ([809154b](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/809154bc236060ad2aed53beb4ac85c7d8a220ff))

## [0.11.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.10.1...v0.11.0) (2026-07-01)


### Features

* **opencode:** reduce read/inspection approval fatigue in permissions ([#179](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/179)) ([e840ae4](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/e840ae4f5fbcfa0e412b1bfdbc3f26f45cb22525))


### Bug Fixes

* **docs:** harden Docker install (no curl|sudo sh) ([#187](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/187)) ([1706af3](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/1706af37caf5028ab6249465cf3d7133409e0541))
* **qsbx:** repair stale usai placeholders ([#182](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/182)) ([4b3c7e0](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/4b3c7e00ebe6c11ff46dc021655bf97aaf628c45))

## [0.10.1](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.10.0...v0.10.1) (2026-06-26)


### Bug Fixes

* correct CODING_PRACTICES.md link ([#176](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/176)) ([3beba66](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3beba66507a965f5e775562467740ce77f31ec43))
* **qsbx:** consolidate duplicate USAi secrets and attach by --name ([#159](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/159)) ([039013f](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/039013f792d2b8d490a45b0d13c8845883aab4d0))

## [0.10.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.9.0...v0.10.0) (2026-06-12)


### Features

* add key rotation script ([6503fc8](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/6503fc80848d9dfe3d5f48eca5bf3b9a473bf638))
* Better rotation script. ([33c22a1](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/33c22a135258c17f2433c7d833bb5b3a5b13a222))
* **qsbx:** validate USAi key and offer rotation before attach ([#143](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/143)) ([14c4cc5](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/14c4cc583d86811410b5f6af7dca1b7debe38a90)), closes [#140](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/140)
* **sync:** automate USAI model sync for opencode templates ([26e777b](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/26e777bebac5e658226841448fc48e54cb14d47c)), closes [#117](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/117) [#118](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/118) [#119](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/119)
* **template:** add comprehensive commented examples for OpenCode config ([#123](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/123)) ([0ed5771](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/0ed5771b9d33498a8c30580b5cadec11e3890e96))
* **template:** add headers for agentic traffic identification ([#125](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/125)) ([a54f7e6](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/a54f7e635bac90e0d55c40ac707d48f2fe7b15ee))


### Bug Fixes

* Apply suggestion from [@mogul](https://github.com/mogul) ([edeba92](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/edeba922b22309946aae81979aea4e9eec0bfdc6))
* **ci:** add permissions block to release workflow ([#129](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/129)) ([27b019e](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/27b019ede8822074705b20fe0b15fe3cbfc64626))
* **ci:** correct action SHA pins for usai-model-sync workflow ([1579774](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/15797744c9e7b613282edcecf34a19f29800acd5))
* **ci:** track package-lock.json for reproducible CI builds ([59762bd](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/59762bd86a2a5a3d6b084c17071c1080c2adce49))
* **ci:** update markdownlint-cli2-action SHA to v23.2.0 ([#135](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/135)) ([3b38acb](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/3b38acb67d12f6beb405f9fb8c88b5e01e460c84))
* clarify rotation steps ([4e6255f](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/4e6255fd5102d1986e650d551deafc22bda20d77))
* clarify rotation steps ([934497d](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/934497db283bc0a417249b1e02f6e4670bbc9914))
* Formatting, typos ([ef65361](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ef65361ccdc0ccc44f4f2c4185a3b1d55d0907fb))
* opencode PR suggestion bugs ([9ce4664](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/9ce46642435a9464147c87ed2b18089c564a3cf0))
* prettier, formatting, and fix link to guidance ([dec8d11](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/dec8d11667c70a79fed2328bdb3ff3e35aa5b70f))
* **sync:** improve API error messages for debugging ([2bcf082](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/2bcf0821b14960ef3e18a78a9fe688fe28a4d694))
* Use QS_SBX var ([ad17ad7](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/ad17ad7a4a18616dfe58b0c51f2a8e724946e1a3))
* **web:** run opencode web detached via sbx exec ([#147](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/147)) ([70cf626](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/70cf62699f2ac6e6d1b5711768f069326bcff127))

## [0.9.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.8.1...v0.9.0) (2026-05-29)

### Features

* add opencode web ([b462efc](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/b462efc34a71c2264e8f56f40832d57665d07178))
* add opencode web ([#86](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/86)) ([b462efc](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/b462efc34a71c2264e8f56f40832d57665d07178))

### Bug Fixes

* reconcile files used in init-project and update makefile to current standards ([#82](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/82)) ([5e2f529](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5e2f529d13f3b660a95ae60a2d4f4a761ca3d8b5))

## [0.8.1](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.8.0...v0.8.1) (2026-05-28)

### Bug Fixes

* **docs:** correct broken related_files links in frontmatter ([#74](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/74)) ([2af5b26](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/2af5b26272bfafd46568b20620e8a1bdca18e0be))

## [0.8.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.7.0...v0.8.0) (2026-05-28)

### Features

* **bootstrap:** add init-project script for project bootstrapping ([#70](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/70)) ([0715e19](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/0715e1958535d8435a1087fb5dcdc4a5ddc3faf5))

### Bug Fixes

* use `sbx secret set-custom` for USAI_API_KEY ([#57](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/57)) ([56da7c5](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/56da7c523b88e6a7093091bc86f3a31bf846c9b3))

## [0.7.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.6.1...v0.7.0) (2026-05-27)

### Features

* **zed:** add zed editor integration and task runner setup ([#45](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/45)) ([0aff745](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/0aff745145dd4a51a49f90454abfe01d531127dd))

## [0.6.1](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.6.0...v0.6.1) (2026-05-27)

### Bug Fixes

* correct invocations of sbx version and policy ([#36](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/36)) ([d2ff60e](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/d2ff60eb3d41fbe17bc14e7220c63f67e6a37a36))

## [0.6.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.5.0...v0.6.0) (2026-05-26)

### Features

* **ci:** add minimal pre-commit config (opt-in) for secret detection ([#35](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/35)) ([b40149a](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/b40149af97edfe6e9007d2defe18815ea74f33e5)), closes [#34](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/34)
* **config:** expand opencode.jsonc with models, permissions, and compaction ([#29](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/29)) ([b6270ca](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/b6270ca1ef2eb905f54cf5b3873c0723d5392af5))

## [0.5.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.4.0...v0.5.0) (2026-04-22)

### Features

* add workspace structure and makefile for simplified setup ([#20](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/20)) ([abd22e8](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/abd22e8629b7912b5cc34835b37c4457fe7f7cee))

## [0.4.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.3.0...v0.4.0) (2026-04-14)

### Features

* **templates:** add bootstrap files for copying quickstart to other repos ([7ea07e7](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/7ea07e782a7623588415a97cef8884a667299b64))

## [0.3.0](https://github.com/GSA-TTS/agentic-coding-quickstart/compare/v0.2.0...v0.3.0) (2026-04-14)

### Features

* add semver, conventional commits, and automated releases ([#12](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/12)) ([5c3cdfb](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/5c3cdfb0c11f16d8253500bfcadf299abedd07c1))

### Bug Fixes

* **ci:** migrate from hello-please to release-please ([583dca5](https://github.com/GSA-TTS/agentic-coding-quickstart/commit/583dca5c3390268536aad47ff8323726855660d2))
