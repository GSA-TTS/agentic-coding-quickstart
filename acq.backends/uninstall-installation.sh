#!/bin/bash
# Installation ownership and migrated-state checks for the shared recovery engine.
# State roots are initialized by the companion uninstall module.
# shellcheck disable=SC2154,SC2034

uninstall_installation_inventory() {
  local name line marker
  uninstall_install="${ACQ_INSTALL_DIR:-$uninstall_data}"
  [ "$uninstall_install" = "$uninstall_data" ] || {
    uninstall_error 'Custom ACQ_INSTALL_DIR requires manual ownership review; no files removed.'; return 1; }
  uninstall_validate_root "$uninstall_install" acq || return 1
  uninstall_preview_root="$HOME/.local/share/acq-python-preview"
  uninstall_preview_inventory || return 1
  uninstall_owned=()
  uninstall_marked=0
  marker="$uninstall_install/.acq-v1-install"
  if { [ -e "$uninstall_install/.acq-uninstalled" ] || [ -L "$uninstall_install/.acq-uninstalled" ] ||
    [ -e "$uninstall_install/.acq-uninstall-pending" ] || [ -L "$uninstall_install/.acq-uninstall-pending" ]; } &&
    [ ! -f "$marker" ]; then
    uninstall_error 'Uninstall transaction ownership manifest is missing. Review the installation manually; no files removed.'; return 1
  fi
  if [ -e "$uninstall_install/.acq-uninstalled" ] || [ -L "$uninstall_install/.acq-uninstalled" ]; then
    uninstall_validate_root "$uninstall_install/.acq-uninstalled" .acq-uninstalled || return 1
    [ -f "$uninstall_install/.acq-uninstalled" ] || { uninstall_error 'The exhausted ownership marker must be a regular file; no files removed.'; return 1; }
  fi
  if [ -e "$uninstall_install/.acq-uninstall-pending" ] || [ -L "$uninstall_install/.acq-uninstall-pending" ]; then
    uninstall_validate_root "$uninstall_install/.acq-uninstall-pending" .acq-uninstall-pending || return 1
    [ -d "$uninstall_install/.acq-uninstall-pending" ] || { uninstall_error 'The pending installation path must be a directory; no files removed.'; return 1; }
    uninstall_pending_inventory || return 1
  fi
  if [ -e "$marker" ] || [ -L "$marker" ]; then
    uninstall_validate_root "$marker" .acq-v1-install || return 1
    [ -f "$marker" ] || { uninstall_error 'The installation ownership manifest must be a regular file; no files removed.'; return 1; }
    uninstall_marked=1
    IFS= read -r line < "$marker" || {
      uninstall_error 'Cannot read installation ownership manifest version header; no files removed.'; return 1; }
    case "$line" in ''|*[!0-9a-zA-Z.+-]*)
      uninstall_error 'Invalid installation ownership manifest version header; no files removed.'; return 1 ;; esac
    while IFS= read -r name || [ -n "$name" ]; do
      case "$name" in
        acq|acq-python|acq.cmd|acq.ps1|acq.backends|py-acq|wheelhouse|LICENSE|README.md|provenance.json|install.ps1|uninstall.command)
          uninstall_owned+=("$name") ;;
        *) uninstall_error "unknown owned installation entry: $name"; return 1 ;;
      esac
    done < <(tail -n +2 "$marker")
    if [ "${#uninstall_owned[@]}" = 0 ] && [ ! -f "$uninstall_install/.acq-uninstalled" ]; then
      uninstall_error 'Empty installation ownership manifest; no files removed.'; return 1
    fi
  elif [ -e "$uninstall_install/py-acq" ] || [ -L "$uninstall_install/acq-python" ]; then
    uninstall_error 'Python installation ownership marker is missing. Review its files manually.'; return 1
  fi
}

uninstall_installation_remove() {
  local name entry
  uninstall_preview_remove || return 1
  if [ "$uninstall_marked" = 1 ]; then
    for name in ${uninstall_owned[@]+"${uninstall_owned[@]}"}; do
      # Top-level symlinks are unlinked, never traversed; directories are removed
      # only if listed in the validated installer marker.
      mkdir -p "$uninstall_install/.acq-uninstall-pending" || return 1
      # Move first: a pending entry proves the original pathname was relinquished
      # even if the manifest update was interrupted. Never move it twice.
      if [ ! -e "$uninstall_install/.acq-uninstall-pending/$name" ] && [ ! -L "$uninstall_install/.acq-uninstall-pending/$name" ]; then
        if [ -e "$uninstall_install/$name" ] || [ -L "$uninstall_install/$name" ]; then
          mv -- "$uninstall_install/$name" "$uninstall_install/.acq-uninstall-pending/$name" || return 1
        else
          # An empty payload is durable evidence that the absent original name
          # was relinquished, even if the following manifest update fails.
          mkdir "$uninstall_install/.acq-uninstall-pending/$name" || return 1
        fi
      fi
      uninstall_manifest_drop "$name" || return 1
      uninstall_pending_remove "$name" || return 1
    done
    # Finish entries whose manifest claim was removed before an interrupted rm.
    for entry in "$uninstall_install/.acq-uninstall-pending"/*; do
      [ -e "$entry" ] || [ -L "$entry" ] || continue
      uninstall_pending_remove "${entry##*/}" || return 1
    done
    [ ! -d "$uninstall_install/.acq-uninstall-pending" ] || rmdir "$uninstall_install/.acq-uninstall-pending" || return 1
    # Keep exhausted ownership evidence even when no user files remain. Removing
    # it before rmdir creates an interruption window that authorizes legacy rm.
    printf 'Retained exhausted ownership markers in %s for safe retries.\n' "$uninstall_install"
  else
    uninstall_remove_root "$uninstall_install" acq || return 1
  fi
}

uninstall_pending_inventory() {
  local entry name
  for entry in "$uninstall_install/.acq-uninstall-pending"/* \
    "$uninstall_install/.acq-uninstall-pending"/.[!.]* "$uninstall_install/.acq-uninstall-pending"/..?*; do
    [ -e "$entry" ] || [ -L "$entry" ] || continue
    name="${entry##*/}"
    uninstall_owned_name "$name" || { uninstall_error "Unknown pending installation entry: $name"; return 1; }
    # Payload symlinks are unlinked, never followed; other payloads must be
    # regular files or directories accepted by the same removal path checks.
    [ ! -L "$entry" ] || continue
    uninstall_validate_root "$entry" "$name" || return 1
    [ -f "$entry" ] || [ -d "$entry" ] || { uninstall_error "Unsupported pending entry: $name"; return 1; }
  done
}

uninstall_owned_name() {
  case "$1" in acq|acq-python|acq.cmd|acq.ps1|acq.backends|py-acq|wheelhouse|LICENSE|README.md|provenance.json|install.ps1|uninstall.command) return 0 ;; *) return 1 ;; esac
}

uninstall_python_available() { [ -x "$1" ]; }

uninstall_pending_remove() {
  local target="$uninstall_install/.acq-uninstall-pending/$1"
  uninstall_owned_name "$1" || return 1
  if [ -L "$target" ]; then rm -f -- "$target" || return 1
  else uninstall_remove_root "$target" "$1" || return 1; fi
}

uninstall_manifest_drop() {
  local tmp
  tmp=$(mktemp "$uninstall_install/.acq-uninstall-manifest.XXXXXX") || return 1
  awk -v removed="$1" 'NR == 1 || $0 != removed' "$uninstall_install/.acq-v1-install" > "$tmp" || return 1
  # This marker distinguishes exhausted removal from a malformed empty manifest.
  touch "$uninstall_install/.acq-uninstalled" || return 1
  mv -f -- "$tmp" "$uninstall_install/.acq-v1-install" || return 1
}

# The flat config marker needs no Python or YAML parser. Like config_schema,
# check every top-level marker, tolerate supported duplicates, and ignore BOM/
# indented keys. Recovery adds a 1 MiB safety bound; the reader has no size cap.
uninstall_config_target() {
  local file="$1" target remaining part walk="" root
  uninstall_validate_root "${file%/*}" acq || return 1
  # Preserve target newlines instead of letting command substitution strip them.
  target=$(readlink "$file" && printf '.') || return 1
  target="${target%.}"; target="${target%$'\n'}"
  case "$target" in ''|*$'\n'*|*$'\r'*|*'//'*) return 1 ;; esac
  case "$target" in /*) ;; *) target="${file%/*}/$target" ;; esac
  # Reject symlinks even in components later cancelled by '..': lexical
  # normalization must not change which actual file the link denotes.
  remaining="${target#/}"
  while [ -n "$remaining" ]; do
    part="${remaining%%/*}"
    walk="$walk/$part"
    [ ! -L "$walk" ] || return 1
    [ "$remaining" != "$part" ] || break
    remaining="${remaining#*/}"
  done
  [ -f "$target" ] || return 1
  # Lexically resolve a single link's relative target. Validation below rejects
  # symlink ancestors, another final link, ownership changes and escapes HOME.
  target=$(printf '%s\n' "$target" | LC_ALL=C awk -F/ '{
    n=0; for(i=1;i<=NF;i++) { if($i=="" || $i==".") continue;
      if($i=="..") { if(!n) exit 1; n-- } else a[++n]=$i }
    for(i=1;i<=n;i++) printf "/%s",a[i]; printf "\n"
  }') || return 1
  uninstall_validate_root "$target" "${target##*/}" || return 1
  # A target inside another cleanup root cannot be promised preservation.
  for root in "$uninstall_data" "$uninstall_state" "$uninstall_config" "$uninstall_cache" "$uninstall_clone" "$uninstall_msb_home" "$uninstall_preview_root"; do
    case "$target" in "$root"|"$root"/*) return 1 ;; esac
  done
  printf '%s\n' "$target"
}

uninstall_config_marker() {
  local file="$1" size
  if [ -L "$file" ]; then
    file=$(uninstall_config_target "$file") || return 1
  else
    uninstall_validate_root "$file" config.yaml || return 1
  fi
  [ -f "$file" ] && [ -r "$file" ] || return 1
  size=$(LC_ALL=C wc -c < "$file") || return 1
  [ "$size" -le 1048576 ] || return 1
  LC_ALL=C awk '
    /^schema[ \t\r\013\014]*:/ {
      line=$0
      # Python str regex \s includes these UTF-8 Unicode whitespace sequences
      # and ASCII file/group/record/unit separators, unlike C-locale awk space.
      gsub(/\302\205|\302\240|\341\232\200|\342\200[\200-\212]|\342\200\250|\342\200\251|\342\200\257|\342\201\237|\343\200\200|[\034-\037]/," ",line)
      if(line !~ /^schema[ \t]*:[ \t\r\013\014]*[0-9]+[ \t\r\013\014]*(#.*)?$/) exit 1
      sub(/^schema[ \t]*:[ \t\r\013\014]*/,"",line)
      sub(/[^0-9].*$/,"",line)
      if(length(line)>4300) exit 1
      sub(/^0*/,"",line)
      if(line!="1") exit 1
    }
  ' "$file" || return 1
}

# Versioned JSON records need a parser, not shell pattern matching. Use an existing local
# interpreter before any deletion, never acquire a runtime or migrate state.
uninstall_migrated_state() (
  local file python="" candidate
  # Writers preserve leading dots in record names. Scope dotglob to this
  # subshell so both hidden records and nested family directories are checked
  # without changing glob behavior in the caller (including Bash 3.2).
  shopt -s dotglob
  for file in "$uninstall_state/msb"/*.json "$uninstall_state/sbx"/*.json \
    "$uninstall_state/provider-credentials"/*.json "$uninstall_state/github-scope"/*/*.json \
    "$uninstall_state/msb-secret-bindings"/*.json "$uninstall_state/kit-sources"/*.json \
    "$uninstall_state/provenance"/*/*.json "$uninstall_state/kit-consent"/*/*.json \
    "$uninstall_state/kit-applied"/*/*.json "$uninstall_state/secret-rev"/*.json "$uninstall_state/generation" \
    "${uninstall_secrets:-$HOME/.local/share/acq/secrets}/.acq-authority-file.json" \
    "${uninstall_meta:-$HOME/.local/share/acq/secret-meta}/.acq-authority-metadata.json" \
    "${uninstall_config:-$HOME/.config/acq}/config.yaml"; do
    [ -e "$file" ] || [ -L "$file" ] || continue
    if [ "$file" = "${uninstall_config:-$HOME/.config/acq}/config.yaml" ]; then
      uninstall_config_marker "$file" || { uninstall_error "Unknown or invalid flat config marker: $file"; return 1; }
      continue
    fi
    uninstall_validate_root "$file" "${file##*/}" || return 1
    # System parsers are independent of the user-writable installation being
    # removed. Never execute its private runtime during destructive inventory.
    if [ -z "$python" ]; then
      for candidate in /usr/bin/python3 /usr/local/bin/python3 /opt/homebrew/bin/python3; do
        uninstall_python_available "$candidate" || continue
        if "$candidate" -I -c 'import json, sys; assert json.loads("{\"schema\":1}")["schema"] == 1' </dev/null; then
          python="$candidate"; break
        fi
        uninstall_error "Python parser failed at $candidate; trying the next system parser."
      done
    fi
    [ -n "$python" ] || { uninstall_error 'JSON state needs a working system Python 3 parser at /usr/bin/python3, /usr/local/bin/python3, or /opt/homebrew/bin/python3. Repair or install one before retrying; no files removed.'; return 1; }
    "$python" -I - "$file" "$uninstall_state" <<'PY' || { uninstall_error "Unknown or invalid migrated state: $file"; return 1; }
import hashlib, json, re, sys
from pathlib import Path
path = Path(sys.argv[1])
def unique(pairs):
    doc = {}
    for key, value in pairs:
        if key in doc:
            raise ValueError("duplicate field")
        doc[key] = value
    return doc
with open(sys.argv[1], encoding="utf-8") as stream:
    record = json.load(stream, object_pairs_hook=unique)
schemas = (1, 2) if path.parent.name == "msb-secret-bindings" else (1,)
revision = path.parent.name == "secret-rev"
legacy_revision = revision and isinstance(record, dict) and set(record) == {"committed", "pending"}
# Only direct backend sandbox records have the schema-less legacy-v0 contract
# in state._record_from_path and migration._record_schema. No migration runs here.
sandbox = path.parent in (Path(sys.argv[2]) / "msb", Path(sys.argv[2]) / "sbx")
legacy_sandbox = sandbox and isinstance(record, dict) and record.get("schema") is None
if not isinstance(record, dict) or (not legacy_revision and not legacy_sandbox and (
        type(record.get("schema")) is not int or record["schema"] not in schemas)):
    sys.exit(1)
minimum = record.get("min_reader", 1)
if type(minimum) is not int or minimum > max(schemas):
    sys.exit(1)
def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None
def authority_ok(a):
    return a is None or (isinstance(a, dict) and set(a) == {"kind", "id", "location"}
        and a["kind"] in ("file", "dpapi", "metadata", "provider-pin")
        and matches(r"a:[0-9a-f]{32}", a["id"]) and matches(r"[0-9a-f]{64}", a["location"]))
if path.name in (".acq-authority-file.json", ".acq-authority-metadata.json"):
    # Mirror secret_revision.authority's compatibility checks. A valid marker
    # with a different kind/location is stale, not malformed, and may be removed.
    if set(record) != {"schema", "authority"} or record["authority"] is None or not authority_ok(record["authority"]):
        sys.exit(1)
    sys.exit(0)
def env_ok(value):
    forbidden = ("PATH IFS ENV HOME SHELLOPTS BASHOPTS PS4 CDPATH TMPDIR TMP TEMP SHELL USER LOGNAME "
        "LANG LANGUAGE COMSPEC SYSTEMROOT WINDIR PATHEXT USERPROFILE HOMEDRIVE HOMEPATH "
        "APPDATA LOCALAPPDATA PROGRAMDATA HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY "
        "SSL_CERT_FILE SSL_CERT_DIR REQUESTS_CA_BUNDLE CURL_CA_BUNDLE").split()
    prefixes = ("ACQ_", "MSB_", "SBX_", "XDG_", "LD_", "DYLD_", "PYTHON", "GIT_", "BASH_", "LC_")
    return matches(r"[A-Z][A-Z0-9_]*", value) and value not in forbidden and not value.startswith(prefixes)
def apply_ok(e):
    fields = {"source", "scope", "env", "host", "authority", "revision", "applied_revision", "attempt", "status", "status_at"}
    if not isinstance(e, dict) or set(e) != fields:
        return False
    if e["status"] not in ("applied", "pending", "failed", "unknown") or e["source"] not in ("sandbox", "global", "environment"):
        return False
    if (e["source"] == "sandbox" and not matches(r"[A-Za-z0-9_-]+", e["scope"])) or (
            e["source"] != "sandbox" and e["scope"] is not None):
        return False
    if not env_ok(e["env"]) or not isinstance(e["host"], str) or not e["host"]:
        return False
    a = e["authority"]
    if not isinstance(a, dict) or set(a) != {"value", "endpoint"}:
        return False
    v, p = a["value"], a["endpoint"]
    if v is not None and not (isinstance(v, dict) and authority_ok(v) and v["kind"] in ("file", "dpapi")):
        return False
    if p is not None and p != "builtin-v1" and not (isinstance(p, dict) and authority_ok(p) and p["kind"] == "metadata"):
        return False
    for key in ("revision", "applied_revision"):
        if e[key] is not None and not matches(r"r:[0-9a-f]{32}(?:\+r:[0-9a-f]{32})?", e[key]):
            return False
    if not matches(r"t:[0-9a-f]{32}", e["attempt"]) or not matches(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", e["status_at"]):
        return False
    if e["revision"] is not None and (v is None or p is None):
        return False
    if e["source"] == "environment" and (e["revision"] is not None or e["applied_revision"] is not None or e["status"] != "unknown"):
        return False
    if e["status"] == "applied":
        return e["revision"] is not None and e["applied_revision"] == e["revision"]
    return e["applied_revision"] is None
if path.parent.name == "msb-secret-bindings":
    # Match held_path/held_read and apply_record, without importing the installation.
    name = record.get("sandbox")
    if not isinstance(name, str):
        sys.exit(1)
    filename = re.sub(r"[^A-Za-z0-9._-]", "_", name) + "." + hashlib.sha256(name.encode("utf-8")).hexdigest()[:8] + ".json"
    if path.name != filename:
        sys.exit(1)
    bindings, complete, services = record.get("bindings"), record.get("complete"), record.get("services")
    if not isinstance(bindings, dict) or not isinstance(complete, bool) or not isinstance(services, list):
        sys.exit(1)
    if not all(env_ok(k) and isinstance(v, dict) and all(isinstance(v.get(f), str) for f in ("service", "host", "scope"))
               for k, v in bindings.items()) or not all(isinstance(s, str) for s in services):
        sys.exit(1)
    if record["schema"] == 2:
        apply = record.get("apply")
        if not matches(r"i:[0-9a-f]{32}", record.get("instance")) or not isinstance(apply, dict) or not all(
                matches(r"[A-Za-z0-9_-]+", k) and apply_ok(v) for k, v in apply.items()):
            sys.exit(1)
    possible = record.get("possible_bindings", [])
    if not isinstance(possible, list) or not all(isinstance(e, dict) and set(e) == {"env", "service", "host", "scope"}
            and env_ok(e["env"]) and matches(r"[A-Za-z0-9_-]+", e["service"])
            and isinstance(e["host"], str) and bool(e["host"]) and e["scope"] in ("global", "sandbox") for e in possible):
        sys.exit(1)
if path.name == "generation":
    gen = record.get("generation")
    if type(gen) is not int or not 0 <= gen <= 2:
        sys.exit(1)
    done = record.get("bash_import_done", [])
    marks = {"sandboxes", "sandboxes:msb", "sandboxes:sbx", "kit_sources", "provider_credentials"}
    if not isinstance(done, list) or any(not isinstance(p, str) or p not in marks for p in done):
        sys.exit(1)
    if gen < 1 and any(k.startswith("bash_import_") for k in record):
        sys.exit(1)
    if "bash_import_warned" in record and not isinstance(record["bash_import_warned"], str):
        sys.exit(1)
    warnings = record.get("bash_import_warnings", [])
    if not isinstance(warnings, list) or any(not isinstance(w, str) for w in warnings):
        sys.exit(1)
if revision:
    if not re.fullmatch(r"acq\.[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)?", path.stem):
        sys.exit(1)
    if not legacy_revision and set(record) != {"schema", "committed", "pending", "authority"}:
        sys.exit(1)
    for field in ("committed", "pending"):
        token = record[field]
        if token is not None and (not isinstance(token, str) or not re.fullmatch(r"r:[0-9a-f]{32}", token)):
            sys.exit(1)
    if not legacy_revision:
        auth = record["authority"]
        if not isinstance(auth, dict) or set(auth) != {"value", "metadata"} or not all(authority_ok(a) for a in auth.values()):
            sys.exit(1)
PY
  done
)
