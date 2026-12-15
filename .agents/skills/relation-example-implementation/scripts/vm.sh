#!/usr/bin/env bash
# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

# Run paas-charm's Juju-level tests in a multipass VM, from the host. The script copies itself
# and run_juju_tests.sh into the VM, and runs the VM-side steps there with --in-vm.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: vm.sh [--vm NAME] [--repo DIR] [--dry-run] <command> [options]

Run it on the host, from the paas-charm checkout or with --repo.

Commands:
  setup [--cpus N] [--memory SIZE] [--disk SIZE] [--concierge FILE]
      Create the VM or reuse it, mount the checkout, install concierge, rockcraft, tox
      and opcli, provision Juju with concierge (default: concierge-juju3.yaml), and hold
      automatic snap refreshes. The first setup takes 20 to 40 minutes.
  info
      Show the VM's resources, free disk and storage capacity for new volumes, whether
      snap refreshes are held, the Juju controllers and models, the built rocks and
      charms, and the active run.
  sync
      Copy the mounted checkout into the build copy, ~/paas-charm-it.
  build [--modules MODULE...] [--rock NAME]... [--charm NAME]... [--base REF]
        [--force] [--no-push]
      Sync, then build the rocks and charms that the modules deploy, or the named
      ones. Without names or modules, it builds what the modules selected by
      affected_modules.py deploy. It skips each artifact whose sources didn't change
      since its last build, unless --force, then pushes the rock images.
  run --label NAME [--model NAME [--reuse-model]] [--compare] [--repeat N]
      [--keep-models] [--timeout SECONDS] [--all] [--] CASE...
      Start run_juju_tests.sh in the background in the VM, and return. A case is a
      module or a pytest node ID, with optional pytest arguments in the same quoted
      string. --reuse-model keeps the model and its deployments between runs.
      --compare also runs every case in the base copy (see base). One run at a time.
  wait --label NAME [--interval SECONDS]
      Wait until the run ends, then print its summary. Exits with 0 only when every
      run passed. Logs: <checkout>/test-logs/<label>-*.log.
  stop --label NAME
      Stop a run and its tests.
  base --ref REF [--modules MODULE...] [--rock NAME]... [--charm NAME]... [--force]
      Copy REF of the checkout into ~/paas-charm-main, and build the rocks and charms
      there, for run --compare.
  exec COMMAND
      Run a shell command in the VM, in the build copy.

Options:
  --vm NAME    The multipass instance (default: $PAAS_CHARM_VM, otherwise paas-charm).
  --repo DIR   The paas-charm checkout on the host (default: the current checkout).
  --dry-run    Print the commands that change something instead of running them, and change
               nothing on the host or in the VM. exec prints its command.
EOF
}

VM_HOME=/home/ubuntu
MOUNT=$VM_HOME/paas-charm
BUILD=$VM_HOME/paas-charm-it
BASE=$VM_HOME/paas-charm-main
BIN=$VM_HOME/.paas-relation-example
RUNS=$BIN/runs
# A dry run streams this script into the VM's bash, where BASH_SOURCE is empty.
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)

vm=${PAAS_CHARM_VM:-paas-charm}
repo=""
dry_run=false
scripts_installed=false

die() {
    echo "error: $*" >&2
    exit 2
}

need_value() {
    if [ $# -lt 2 ] || [ -z "$2" ]; then
        die "$1 needs a value"
    fi
}

# Run a command that changes something, or print it in a dry run.
run() {
    if [ "$dry_run" = true ]; then
        printf '+'
        printf ' %q' "$@"
        echo
    else
        "$@"
    fi
}

valid_label() {
    [[ $1 =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || die "a label has letters, digits, '.', '_' and '-'"
}

# ---------------------------------------------------------------------------------------------
# VM side. These functions run inside the VM, through `vm.sh --in-vm <command>`.
# ---------------------------------------------------------------------------------------------

# artifact_tool <copy> hash|built <rock|charm> <name>: hash an artifact's sources, or check that
# build/artifacts.build.yaml lists a build of it.
artifact_tool() {
    python3 - "$@" <<'PY'
import hashlib
import os
import sys
from pathlib import Path

import yaml

copy, action, kind, name = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
data = yaml.safe_load((copy / "artifacts.yaml").read_text()) or {}
keys = {"rocks": "rockcraft-yaml", "charms": "charmcraft-yaml"}
entries = {entry["name"]: entry for entry in data.get(kind + "s") or []}
if name not in entries:
    sys.exit(f"{kind} {name} isn't in artifacts.yaml")
if action == "built":
    path = copy / "build/artifacts.build.yaml"
    built = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
    names = {entry.get("name") for entry in built.get(kind + "s") or [] if entry.get("builds")}
    sys.exit(0 if name in names else 1)
directory = (copy / entries[name][keys[kind + "s"]]).parent
nested = {
    (copy / entry[key]).parent
    for group, key in keys.items()
    for entry in data.get(group) or []
    if (copy / entry[key]).parent != directory and directory in (copy / entry[key]).parents
}
skipped = {".git", ".tox", ".venv", "venv", "node_modules", "target", "__pycache__", "build",
           "parts", "stage", "prime", "test-logs"}
digest = hashlib.sha256()
for root, dirs, files in os.walk(directory):
    base = Path(root)
    dirs[:] = sorted(d for d in dirs if d not in skipped and base / d not in nested)
    for file in sorted(files):
        if file.endswith((".rock", ".charm")):
            continue
        path = base / file
        digest.update(str(path.relative_to(directory)).encode())
        digest.update(os.readlink(path).encode() if path.is_symlink() else path.read_bytes())
print(digest.hexdigest()[:16])
PY
}

recorded() {
    local file=$1 key=$2
    [ -f "$file" ] || return 0
    awk -v key="$key" '$1 == key { value = $2 } END { if (value) print value }' "$file"
}

record() {
    local file=$1 key=$2 value=$3
    mkdir -p "$(dirname "$file")"
    { [ -f "$file" ] && awk -v key="$key" '$1 != key' "$file"; echo "$key $value"; } > "$file.new"
    mv "$file.new" "$file"
}

vm_sync() {
    run rsync -a --delete --exclude .git --exclude .tox --exclude .venv --exclude build \
        --exclude target --exclude test-logs --exclude node_modules --exclude '*.rock' \
        --exclude '*.charm' "$MOUNT/" "$BUILD/"
}

vm_build() {
    local copy=$BUILD sync=true force=false push=true fresh=false kind name
    local -a artifacts=()
    while [ $# -gt 0 ]; do
        case $1 in
            --copy) need_value "$@"; copy=$2; shift 2 ;;
            --no-sync) sync=false; shift ;;
            --fresh) fresh=true; shift ;;
            --force) force=true; shift ;;
            --no-push) push=false; shift ;;
            --rock | --charm) need_value "$@"; artifacts+=("${1#--}:$2"); shift 2 ;;
            *) die "build: unknown option $1" ;;
        esac
    done
    [ "$sync" = true ] && vm_sync
    # A dry run doesn't sync or create copies, so it hashes the sources that the sync would copy,
    # and builds everything in a copy that it would create or replace (--fresh).
    local sources=$copy
    if [ "$dry_run" = true ]; then
        [ "$sync" = true ] && sources=$MOUNT
        [ -d "$copy" ] || fresh=true
    else
        fresh=false
    fi
    if [ "$fresh" != true ]; then
        [ -d "$copy" ] || die "$copy doesn't exist"
        cd "$copy"
    fi
    run mkdir -p "$copy/build" "$MOUNT/test-logs"
    local hashes=$copy/build/vm-sh-hashes log
    log=$MOUNT/test-logs/build-$(date -u +%Y%m%d-%H%M%S).log
    local failures=0 rocks_to_push=false hash start
    for artifact in "${artifacts[@]}"; do
        kind=${artifact%%:*}
        name=${artifact#*:}
        if [ "$fresh" = true ]; then
            echo "$kind $name: building in the new copy"
            [ "$kind" = rock ] && rocks_to_push=true
            run opcli artifacts build "--$kind" "$name"
            continue
        fi
        if ! hash=$(artifact_tool "$sources" hash "$kind" "$name"); then
            failures=$((failures + 1))
            continue
        fi
        if [ "$kind" = rock ] && [ "$(recorded "$hashes" "pushed:$name")" != "$hash" ]; then
            rocks_to_push=true
        fi
        if [ "$force" != true ] && [ "$(recorded "$hashes" "$kind:$name")" = "$hash" ] &&
            artifact_tool "$copy" built "$kind" "$name"; then
            echo "$kind $name: up to date"
            continue
        fi
        echo "$kind $name: building, log $(basename "$log")"
        start=$(date +%s)
        if [ "$dry_run" = true ]; then
            run opcli artifacts build "--$kind" "$name"
        elif opcli artifacts build "--$kind" "$name" >> "$log" 2>&1; then
            record "$hashes" "$kind:$name" "$hash"
            echo "  built in $((($(date +%s) - start) / 60)) min"
        else
            echo "  FAILED: see $log"
            failures=$((failures + 1))
        fi
    done
    if [ "$push" = true ] && [ "$rocks_to_push" = true ] && [ "$failures" -eq 0 ]; then
        echo "Pushing the rock images, log $(basename "$log")"
        if [ "$dry_run" = true ]; then
            run opcli artifacts push-images --missing-registry deploy
        elif opcli artifacts push-images --missing-registry deploy >> "$log" 2>&1; then
            for artifact in "${artifacts[@]}"; do
                [ "${artifact%%:*}" = rock ] || continue
                name=${artifact#*:}
                record "$hashes" "pushed:$name" "$(recorded "$hashes" "rock:$name")"
            done
        else
            echo "  FAILED: see $log"
            failures=$((failures + 1))
        fi
    fi
    [ "$failures" -eq 0 ]
}

# Copy a commit of the checkout into a directory, and record the commit there.
export_commit() {
    git -c safe.directory="$MOUNT" -C "$MOUNT" archive --format=tar "$1" | tar -x -C "$2"
    echo "$1" > "$2/.vm-sh-ref"
}

vm_base() {
    local ref="" commit replace=false
    local -a rest=() fresh=()
    while [ $# -gt 0 ]; do
        case $1 in
            --ref) need_value "$@"; ref=$2; shift 2 ;;
            *) rest+=("$1"); shift ;;
        esac
    done
    [ -n "$ref" ] || die "base needs --ref"
    commit=$(git -c safe.directory="$MOUNT" -C "$MOUNT" rev-parse --verify "$ref^{commit}") ||
        die "$ref isn't a commit in the checkout"
    if [ "$(cat "$BASE/.vm-sh-ref" 2> /dev/null)" != "$commit" ]; then
        echo "Copying $ref ($commit) into $BASE"
        replace=true
        run rm -rf "$BASE"
        run mkdir -p "$BASE"
        run export_commit "$commit" "$BASE"
    else
        echo "$BASE has $ref ($commit) already"
    fi
    # Git ignores the charm libraries, so take them from the build copy. A dry run doesn't
    # replace the copy, so it looks for each charm in the commit instead.
    local lib charm
    for lib in "$BUILD"/examples/*/charm/lib; do
        [ -d "$lib" ] || continue
        charm=${lib#"$BUILD"/}
        charm=${charm%/lib}
        if [ "$dry_run" = true ] && [ "$replace" = true ]; then
            git -c safe.directory="$MOUNT" -C "$MOUNT" cat-file -e "$commit:$charm" 2> /dev/null ||
                continue
        elif [ ! -d "$BASE/$charm" ] || [ -e "$BASE/$charm/lib" ]; then
            continue
        fi
        run cp -r "$lib" "$BASE/$charm/lib"
    done
    [ "$replace" = true ] && fresh=(--fresh)
    vm_build --copy "$BASE" --no-sync "${fresh[@]}" "${rest[@]}"
}

active_label() {
    local pidfile
    for pidfile in "$RUNS"/*.pid; do
        [ -f "$pidfile" ] || continue
        if kill -0 "$(cat "$pidfile")" 2> /dev/null; then
            basename "$pidfile" .pid
            return 0
        fi
    done
    return 1
}

vm_run() {
    local label="" active pid copy
    local -a args=()
    while [ $# -gt 0 ]; do
        case $1 in
            --label) need_value "$@"; label=$2; shift 2 ;;
            --compare) args+=(--compare "$BASE"); shift ;;
            *) args+=("$1"); shift ;;
        esac
    done
    [ -n "$label" ] || die "run needs --label"
    valid_label "$label"
    if active=$(active_label); then
        die "run $active is still running. Wait for it, or stop it with: vm.sh stop --label $active"
    fi
    [ -d "$BUILD" ] || die "$BUILD doesn't exist. Build first: vm.sh build"
    # Python run with sudo inside a tox environment, as playwright install-deps is, leaves files
    # owned by root there, and tox then fails to update the environment.
    for copy in "$BUILD" "$BASE"; do
        if [ -d "$copy/.tox" ] && [ -n "$(find "$copy/.tox" ! -user "$(id -un)" -print -quit)" ]; then
            echo "Giving $(id -un) back the files that root owns in $copy/.tox"
            run sudo chown -R "$(id -un):$(id -gn)" "$copy/.tox"
        fi
    done
    run mkdir -p "$RUNS" "$MOUNT/test-logs"
    local -a runner=(bash "$BIN/run_juju_tests.sh")
    # A dry run streams the runner from the host instead of using the copy in the VM.
    [ -n "${RUNNER_SOURCE:-}" ] && runner=(bash -c "$RUNNER_SOURCE" run_juju_tests.sh)
    [ "$dry_run" = true ] && runner+=(--dry-run)
    runner+=(--repo "$BUILD" --logs "$MOUNT/test-logs" --label "$label" "${args[@]}")
    if [ "$dry_run" = true ]; then
        "${runner[@]}"
        return
    fi
    setsid nohup "${runner[@]}" > "$MOUNT/test-logs/$label-runner.log" 2>&1 < /dev/null &
    pid=$!
    echo "$pid" > "$RUNS/$label.pid"
    sleep 3
    if ! kill -0 "$pid" 2> /dev/null; then
        tail -n 20 "$MOUNT/test-logs/$label-runner.log" >&2
        die "the run ended at once"
    fi
    echo "Started run $label (pid $pid). Logs: test-logs/$label-*.log in the checkout."
    echo "Wait for it with: vm.sh wait --label $label"
}

vm_active() {
    local label=""
    [ "${1:-}" = --label ] && label=${2:-}
    [ -f "$RUNS/$label.pid" ] && kill -0 "$(cat "$RUNS/$label.pid")" 2> /dev/null
}

vm_stop() {
    local label="" pid
    [ "${1:-}" = --label ] && label=${2:-}
    [ -n "$label" ] || die "stop needs --label"
    [ -f "$RUNS/$label.pid" ] || die "no run is labeled $label"
    pid=$(cat "$RUNS/$label.pid")
    if kill -0 "$pid" 2> /dev/null; then
        run kill -TERM -- "-$pid" 2> /dev/null || run kill -TERM "$pid"
        echo "Stopped run $label. Its models stay; list them with: vm.sh exec 'juju models'"
    else
        echo "Run $label isn't running."
    fi
}

vm_setup_tools() {
    local tag=main concierge=concierge-juju3.yaml snap
    while [ $# -gt 0 ]; do
        case $1 in
            --opcli-tag) need_value "$@"; tag=$2; shift 2 ;;
            --concierge) need_value "$@"; concierge=$2; shift 2 ;;
            *) die "setup-tools: unknown option $1" ;;
        esac
    done
    for snap in concierge astral-uv rockcraft; do
        snap list "$snap" > /dev/null 2>&1 || run sudo snap install "$snap" --classic
    done
    command -v tox > /dev/null || run uv tool install tox --with tox-uv
    command -v opcli > /dev/null ||
        run uv tool install "opcli[cli] @ git+https://github.com/canonical/charm-ci@$tag"
    if command -v juju > /dev/null && juju show-controller concierge-k8s > /dev/null 2>&1; then
        echo "Juju is provisioned already."
    else
        echo "Provisioning Juju with $concierge. This takes 20 to 30 minutes."
        (cd "$MOUNT" && run opcli env provision --concierge "$concierge")
    fi
    # A refresh of the k8s or lxd snap restarts their services, and fails the runs in progress.
    if ! snap refresh --time 2> /dev/null | grep -q '^hold:'; then
        echo "Holding automatic snap refreshes. Release them with: sudo snap refresh --unhold"
        run sudo snap refresh --hold
    fi
}

vm_status() {
    local controller models copy
    if command -v juju > /dev/null; then
        echo "Juju: $(juju version 2> /dev/null)"
        for controller in $(juju controllers --format json 2> /dev/null |
            python3 -c 'import json, sys; print(" ".join(json.load(sys.stdin).get("controllers") or {}))'); do
            models=$(juju models -c "$controller" --format json 2> /dev/null |
                python3 -c 'import json, sys; print(", ".join(m["short-name"] for m in json.load(sys.stdin).get("models", [])))')
            echo "  controller $controller: models ${models:-none}"
        done
        juju show-controller concierge-k8s > /dev/null 2>&1 ||
            echo "  Not provisioned: no concierge-k8s controller. Run: vm.sh setup"
    else
        echo "Juju: not installed. Run: vm.sh setup"
    fi
    echo "Free disk: $(df -h / | awk 'NR == 2 { print $4 " of " $2 }')"
    # The storage driver subtracts every volume's requested size, the controller's 20 GiB included,
    # so new volumes can stay pending while the disk still has free space.
    local capacity
    capacity=$(sudo k8s kubectl get csistoragecapacities -A \
        -o jsonpath='{.items[0].capacity}' 2> /dev/null || true)
    if [ -n "$capacity" ]; then
        python3 - "$capacity" <<'PY'
import re
import sys

value = sys.argv[1]
units = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "": 1}
match = re.fullmatch(r"(\d+)(Ki|Mi|Gi|Ti|)", value)
gib = int(match.group(1)) * units[match.group(2)] / 2**30 if match else None
if gib is None:
    print(f"Storage capacity for new volumes: {value}")
else:
    print(f"Storage capacity for new volumes: {gib:.0f} GiB")
    if gib < 15:
        print("WARNING: new volumes may stay pending. Free disk: see 'Known causes' in task-vm.md.")
PY
    fi
    if snap refresh --time 2> /dev/null | grep -q '^hold:'; then
        echo "Snap refreshes: held ($(snap refresh --time | sed -n 's/^hold: //p'))"
    else
        echo "Snap refreshes: not held. A refresh of k8s or lxd fails the runs in progress;" \
            "'vm.sh setup' holds them."
    fi
    for copy in "$BUILD" "$BASE"; do
        [ -f "$copy/build/artifacts.build.yaml" ] || { echo "$copy: nothing built"; continue; }
        python3 - "$copy" <<'PY'
import sys
from pathlib import Path

import yaml

copy = Path(sys.argv[1])
built = yaml.safe_load((copy / "build/artifacts.build.yaml").read_text()) or {}
ref = copy / ".vm-sh-ref"
label = f"{copy} ({ref.read_text().strip()[:8]})" if ref.exists() else str(copy)
for kind in ("rocks", "charms"):
    names = sorted(e["name"] for e in built.get(kind) or [] if e.get("builds"))
    print(f"{label}: built {kind}: {', '.join(names) or 'none'}")
PY
    done
    local label
    if label=$(active_label); then echo "Active run: $label"; else echo "Active run: none"; fi
    local tool
    for tool in tox opcli rockcraft concierge; do
        command -v "$tool" > /dev/null || echo "Missing tool: $tool. Run: vm.sh setup"
    done
}

in_vm_main() {
    export PATH="$HOME/.local/bin:/snap/bin:$PATH"
    if [ "${1:-}" = --dry-run ]; then
        dry_run=true
        shift
    fi
    local command=${1:-}
    shift || true
    case $command in
        setup-tools) vm_setup_tools "$@" ;;
        status) vm_status ;;
        sync) vm_sync ;;
        build) vm_build "$@" ;;
        base) vm_base "$@" ;;
        run) vm_run "$@" ;;
        active) vm_active "$@" ;;
        stop) vm_stop "$@" ;;
        *) die "unknown VM-side command: $command" ;;
    esac
}

# ---------------------------------------------------------------------------------------------
# Host side.
# ---------------------------------------------------------------------------------------------

info_field() {
    multipass info "$vm" --format json | python3 -c '
import json, sys
info = json.load(sys.stdin)["info"][sys.argv[1]]
field = sys.argv[2]
if field == "state":
    print(info.get("state", ""))
elif field == "mount":
    print((info.get("mounts") or {}).get(sys.argv[3], {}).get("source_path", ""))
elif field == "summary":
    memory = int((info.get("memory") or {}).get("total") or 0)
    disks = (info.get("disks") or {}).values()
    total = sum(int(d.get("total") or 0) for d in disks)
    used = sum(int(d.get("used") or 0) for d in disks)
    cpus = info.get("cpu_count")
    name = sys.argv[1]
    print(f"{name}: {cpus} CPUs, {memory / 2**30:.1f} GiB RAM, "
          f"disk {used / 1e9:.0f} of {total / 1e9:.0f} GB used")
    if memory < 15 * 2**30 or total < 90e9:
        print("WARNING: the tests need 16 GB of RAM and a 100 GB disk. To grow the VM: "
              f"multipass stop {name}; multipass set local.{name}.memory=16G; "
              f"multipass set local.{name}.disk=100G; multipass start {name}")
' "$vm" "$@"
}

vm_exists() {
    multipass info "$vm" > /dev/null 2>&1
}

ensure_running() {
    vm_exists || die "the VM $vm doesn't exist. Create it with: vm.sh setup"
    local state
    state=$(info_field state)
    if [ "$state" != Running ]; then
        echo "Starting $vm ($state)"
        run multipass start "$vm"
        if [ "$dry_run" = true ]; then
            echo "Dry run: $vm isn't running, so the remaining steps can't be shown."
            exit 0
        fi
    fi
    local source
    source=$(info_field mount "$MOUNT")
    if [ -n "$source" ] && [ "$source" != "$repo" ]; then
        echo "warning: $vm mounts $source at $MOUNT, not $repo" >&2
    fi
}

# Run a command in the VM. multipass exec never finishes when its stdin or its stdout is a regular
# file, as when the caller redirects vm.sh's output to a log, so its output always goes through a
# pipe, and callers give its stdin with `< /dev/null` or a pipe.
vm_exec() {
    multipass exec "$vm" -- "$@" | cat
}

install_scripts() {
    [ "$scripts_installed" = true ] && return 0
    vm_exec mkdir -p "$RUNS" < /dev/null
    # Pipe the scripts in: the multipass snap can't read files under /tmp or in hidden directories
    # of $HOME, where skills are often installed, so `multipass transfer` fails there.
    local script
    for script in vm.sh run_juju_tests.sh; do
        vm_exec bash -c "cat > '$BIN/$script' && chmod +x '$BIN/$script'" < "$SCRIPT_DIR/$script"
    done
    scripts_installed=true
}

in_vm() {
    if [ "$dry_run" = true ]; then
        # A dry run leaves the VM as it is, so it streams the scripts instead of copying them.
        {
            printf 'RUNNER_SOURCE=%q\n' "$(cat "$SCRIPT_DIR/run_juju_tests.sh")"
            cat "$SCRIPT_DIR/vm.sh"
        } | vm_exec bash -s -- --in-vm --dry-run "$@"
        return
    fi
    install_scripts
    # multipass exec waits for its stdin to close, which never happens in a background shell.
    vm_exec bash "$BIN/vm.sh" --in-vm "$@" < /dev/null
}

# Run a Python script of this skill with PyYAML available.
python_script() {
    if python3 -c 'import yaml' 2> /dev/null; then
        python3 "$@"
    elif command -v uv > /dev/null; then
        uv run --quiet "$@"
    elif [ -x "$repo/.tox/unit/bin/python" ]; then
        "$repo/.tox/unit/bin/python" "$@"
    else
        die "the scripts need PyYAML: install python3-yaml or uv"
    fi
}

# Print --rock and --charm arguments, one per line, for the given build options.
artifact_args() {
    local -a modules=() named=() options=()
    while [ $# -gt 0 ]; do
        case $1 in
            --modules)
                shift
                while [ $# -gt 0 ] && [[ $1 != --* ]]; do modules+=("$1"); shift; done
                ;;
            --rock | --charm) need_value "$@"; named+=("$1" "$2"); shift 2 ;;
            --base) need_value "$@"; options+=(--base "$2"); shift 2 ;;
            *) die "unknown option $1" ;;
        esac
    done
    if [ ${#named[@]} -gt 0 ]; then
        printf '%s\n' "${named[@]}"
        return
    fi
    [ ${#modules[@]} -gt 0 ] && options+=(--modules "${modules[@]}")
    python_script "$SCRIPT_DIR/affected_modules.py" --repo "$repo" --print build-args \
        "${options[@]}"
}

host_build() {
    local command=$1
    shift
    local -a selection=() flags=() artifacts=()
    while [ $# -gt 0 ]; do
        case $1 in
            --force | --no-push) flags+=("$1"); shift ;;
            --ref) need_value "$@"; flags+=(--ref "$2"); shift 2 ;;
            *) selection+=("$1"); shift ;;
        esac
    done
    local listed
    listed=$(artifact_args "${selection[@]}") || exit 2
    mapfile -t artifacts < <(printf '%s' "$listed")
    if [ ${#artifacts[@]} -eq 0 ]; then
        echo "No rock or charm to build."
        [ "$command" = build ] && { in_vm sync; return 0; }
    fi
    in_vm "$command" "${flags[@]}" "${artifacts[@]}"
}

host_setup() {
    local cpus=8 memory=16G disk=100G concierge=concierge-juju3.yaml tag
    while [ $# -gt 0 ]; do
        case $1 in
            --cpus) need_value "$@"; cpus=$2; shift 2 ;;
            --memory) need_value "$@"; memory=$2; shift 2 ;;
            --disk) need_value "$@"; disk=$2; shift 2 ;;
            --concierge) need_value "$@"; concierge=$2; shift 2 ;;
            *) die "setup: unknown option $1" ;;
        esac
    done
    [ -f "$repo/$concierge" ] || die "$repo/$concierge doesn't exist"
    if ! vm_exists; then
        echo "Creating $vm: $cpus CPUs, $memory RAM, $disk disk"
        run multipass launch 24.04 --name "$vm" --cpus "$cpus" --memory "$memory" \
            --disk "$disk" --timeout 1800
        if [ "$dry_run" = true ]; then
            run multipass mount "$repo" "$vm:$MOUNT"
            echo "Dry run: the VM doesn't exist, so the remaining steps can't be shown."
            return 0
        fi
    fi
    ensure_running
    info_field summary
    local source
    source=$(info_field mount "$MOUNT")
    if [ -z "$source" ]; then
        run multipass mount "$repo" "$vm:$MOUNT"
    elif [ "$source" != "$repo" ]; then
        die "$vm mounts $source at $MOUNT. Unmount it with: multipass umount $vm:$MOUNT"
    fi
    tag=$(sed -n 's/^opcli *= *{.*tag *= *"\([^"]*\)".*/\1/p' "$repo/pyproject.toml" | head -n 1)
    in_vm setup-tools --opcli-tag "${tag:-main}" --concierge "$concierge"
    in_vm status
}

host_wait() {
    local label="" interval=60
    while [ $# -gt 0 ]; do
        case $1 in
            --label) need_value "$@"; label=$2; shift 2 ;;
            --interval) need_value "$@"; interval=$2; shift 2 ;;
            *) die "wait: unknown option $1" ;;
        esac
    done
    [ -n "$label" ] || die "wait needs --label"
    valid_label "$label"
    while in_vm active --label "$label"; do
        sleep "$interval"
    done
    local summary=$repo/test-logs/$label-summary.log
    if [ ! -f "$summary" ]; then
        echo "Run $label left no summary. The end of its runner log:" >&2
        tail -n 20 "$repo/test-logs/$label-runner.log" >&2 2> /dev/null || true
        return 2
    fi
    cat "$summary"
    local failed
    failed=$(sed -n 's/^Done .*: \([0-9][0-9]*\) failed run(s)$/\1/p' "$summary" | tail -n 1)
    if [ -z "$failed" ]; then
        echo "Run $label didn't finish; it may have been stopped." >&2
        return 2
    fi
    [ "$failed" -eq 0 ]
}

main() {
    local -a args=()
    while [ $# -gt 0 ]; do
        case $1 in
            --in-vm) shift; in_vm_main "$@"; return ;;
            --vm) need_value "$@"; vm=$2; shift 2 ;;
            --repo) need_value "$@"; repo=$2; shift 2 ;;
            --dry-run) dry_run=true; shift ;;
            -h | --help) usage; return 0 ;;
            --) args+=("$@"); break ;;
            *) args+=("$1"); shift ;;
        esac
    done
    [ ${#args[@]} -gt 0 ] || { usage >&2; return 2; }
    command -v multipass > /dev/null || die "multipass isn't installed"
    repo=${repo:-$(git rev-parse --show-toplevel 2> /dev/null || true)}
    repo=$(cd "${repo:-.}" && pwd)
    [ -f "$repo/src/paas_charm/charm.py" ] || die "$repo isn't a paas-charm checkout; use --repo"
    local command=${args[0]}
    local -a rest=("${args[@]:1}")
    case $command in
        setup) host_setup "${rest[@]}" ;;
        info)
            ensure_running
            info_field summary
            in_vm status
            ;;
        sync) ensure_running; in_vm sync ;;
        build) ensure_running; host_build build "${rest[@]}" ;;
        base) ensure_running; host_build base "${rest[@]}" ;;
        run) ensure_running; in_vm run "${rest[@]}" ;;
        wait) ensure_running; host_wait "${rest[@]}" ;;
        stop) ensure_running; in_vm stop "${rest[@]}" ;;
        exec)
            ensure_running
            [ ${#rest[@]} -eq 1 ] || die "exec needs one quoted command"
            run multipass exec "$vm" -- bash -lc "cd $BUILD 2> /dev/null || cd; ${rest[0]}" \
                < /dev/null | cat
            ;;
        *) die "unknown command $command. See vm.sh --help" ;;
    esac
}

main "$@"
