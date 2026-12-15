#!/usr/bin/env bash
# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

# Run paas-charm Juju-level test modules the way CI does: each run in a fresh model, after the
# PRE_SCRIPT that spread.yaml assigns to the module, with one log per run and a summary file.
# vm.sh copies it into the test VM and starts it there, after building and pushing artifacts.
set -u

usage() {
    cat <<'EOF'
Usage: run_juju_tests.sh [options] <case>...
       run_juju_tests.sh [options] --all

A case is a test module or pytest node ID, relative to the repository, optionally followed by
pytest arguments without spaces inside them, quoted as one shell argument:
  "tests/integration/integrations/test_opensearch.py"
  "tests/integration/integrations/test_rabbitmq.py -k spring_boot"
  "tests/integration/integrations/test_s3.py::test_s3_integration[flask_app-8000]"

Options:
  --repo DIR             Repository copy to run in (default: current directory).
  --logs DIR             Directory for the logs (default: <repo>/test-logs).
  --label NAME           Prefix of log files, the summary and models (default: it).
  --all                  Run every tests/integration/**/test_*.py module.
  --model NAME           Use this model name for every run instead of one per case. Some tests
                         expect "testing". The model is destroyed and created again for each run.
  --reuse-model          With --model, keep the model and its deployments between runs, and
                         after them, for quick iterations. Fixtures skip apps that exist.
  --compare DIR          Run every case in DIR too, a checkout of the base branch with its own
                         built and pushed artifacts. Runs alternate: base, then branch.
  --repeat N             Run every case N times (default: 1).
  --controller NAME      Kubernetes controller (default: concierge-k8s).
  --lxd-controller NAME  LXD controller of the machine-charm fixtures (default: localhost).
  --keep-models          Keep the models after each run, for debugging.
  --timeout SECONDS      Timeout of each pytest run (default: 7200).
  --dry-run              Print the runs without running anything.
  -h, --help             Show this help.

On Juju 4, every run gets -m "not juju4_incompatible", like the Juju 4 suite in spread.yaml,
unless the case passes its own -m. Exit status: 0 when every run passes, 1 otherwise.
EOF
}

repo=$PWD
logs=""
label=it
all=false
fixed_model=""
reuse_model=false
compare_dir=""
repeat=1
controller=concierge-k8s
lxd_controller=localhost
keep_models=false
timeout_s=7200
dry_run=false
cases=()

need_value() {
    if [ $# -lt 2 ] || [ -z "$2" ]; then
        echo "error: $1 needs a value" >&2
        exit 2
    fi
}

while [ $# -gt 0 ]; do
    case $1 in
        --repo) need_value "$@"; repo=$2; shift 2 ;;
        --logs) need_value "$@"; logs=$2; shift 2 ;;
        --label) need_value "$@"; label=$2; shift 2 ;;
        --all) all=true; shift ;;
        --model) need_value "$@"; fixed_model=$2; shift 2 ;;
        --reuse-model) reuse_model=true; shift ;;
        --compare) need_value "$@"; compare_dir=$2; shift 2 ;;
        --repeat) need_value "$@"; repeat=$2; shift 2 ;;
        --controller) need_value "$@"; controller=$2; shift 2 ;;
        --lxd-controller) need_value "$@"; lxd_controller=$2; shift 2 ;;
        --keep-models) keep_models=true; shift ;;
        --timeout) need_value "$@"; timeout_s=$2; shift 2 ;;
        --dry-run) dry_run=true; shift ;;
        -h | --help) usage; exit 0 ;;
        --) shift; cases+=("$@"); break ;;
        -*) echo "error: unknown option $1" >&2; usage >&2; exit 2 ;;
        *) cases+=("$1"); shift ;;
    esac
done

if ! [[ $repeat =~ ^[1-9][0-9]*$ ]] || ! [[ $timeout_s =~ ^[1-9][0-9]*$ ]]; then
    echo "error: --repeat and --timeout need positive integers" >&2
    exit 2
fi
if [ "$reuse_model" = true ]; then
    if [ -z "$fixed_model" ]; then
        echo "error: --reuse-model needs --model" >&2
        exit 2
    fi
    keep_models=true
fi

check_repo() {
    if [ ! -f "$1/tox.ini" ] || [ ! -d "$1/tests/integration" ]; then
        echo "error: $1 isn't a paas-charm checkout (no tox.ini or tests/integration)" >&2
        exit 2
    fi
}

repo=$(cd "$repo" 2>/dev/null && pwd) || { echo "error: no such directory: $repo" >&2; exit 2; }
check_repo "$repo"
if [ -n "$compare_dir" ]; then
    compare_dir=$(cd "$compare_dir" 2>/dev/null && pwd) || {
        echo "error: no such directory: $compare_dir" >&2
        exit 2
    }
    check_repo "$compare_dir"
fi
logs=${logs:-$repo/test-logs}

if [ "$all" = true ]; then
    mapfile -t cases < <(cd "$repo" && find tests/integration -name 'test_*.py' | sort)
fi
if [ ${#cases[@]} -eq 0 ]; then
    echo "error: give at least one case, or --all" >&2
    usage >&2
    exit 2
fi

if [ "$dry_run" != true ]; then
    for command in juju tox timeout; do
        if ! command -v "$command" > /dev/null; then
            echo "error: $command isn't installed or isn't on PATH" >&2
            exit 2
        fi
    done
    for dir in "$repo" ${compare_dir:+"$compare_dir"}; do
        if [ ! -f "$dir/build/artifacts.build.yaml" ]; then
            echo "warning: $dir/build/artifacts.build.yaml is missing. Run" \
                "'opcli artifacts build' and 'opcli artifacts push-images --missing-registry" \
                "deploy' there first." >&2
        fi
    done
fi

juju_version=$(juju version 2> /dev/null || echo unknown)
marker=()
case $juju_version in
    4.*) marker=(-m "not juju4_incompatible") ;;
esac
original_model=$(juju switch 2> /dev/null || true)

summary=$logs/$label-summary.log
failures=0
[ "$dry_run" = true ] || mkdir -p "$logs"

# tests/integration/integrations/test_s3.py::test_x -> integrations_test_s3, the Spread task name.
task_name() {
    local rel=${1%%::*}
    rel=${rel#tests/integration/}
    rel=${rel%.py}
    echo "${rel//\//_}"
}

# The script that spread.yaml runs before the task, from PRE_SCRIPT/<task>: <script>.
pre_script_of() {
    local dir=$1 task=$2
    [ -f "$dir/spread.yaml" ] || return 0
    grep -E "^[[:space:]]*PRE_SCRIPT/${task}:" "$dir/spread.yaml" | head -1 |
        sed -E 's/^[^:]+:[[:space:]]*//; s/[[:space:]]+$//'
}

# Juju model names: lowercase letters, digits and hyphens. Keep them short for Kubernetes.
model_name() {
    echo "$1" | tr '[:upper:]_' '[:lower:]-' | tr -cd 'a-z0-9-' | cut -c1-50 | sed -E 's/-+$//'
}

destroy_model() {
    timeout 1800 juju destroy-model "$1" --no-prompt --destroy-storage --force
}

run_case() {
    local dir=$1 variant=$2 iteration=$3 case_string=$4
    local -a parts extra args
    read -ra parts <<< "$case_string"
    local target=${parts[0]}
    extra=("${parts[@]:1}")
    local module=${target%%::*}
    local task script prefix model log
    task=$(task_name "$target")
    prefix=$label${variant:+-$variant}
    [ "$repeat" -gt 1 ] && prefix=$prefix-$iteration
    model=$(model_name "${fixed_model:-$prefix-$task}")
    log=$logs/$prefix-$task.log
    local name="${variant:+$variant }${case_string}"
    [ "$repeat" -gt 1 ] && name="run $iteration: $name"

    if [ ! -f "$dir/$module" ]; then
        if [ "$dry_run" = true ]; then
            echo "$name: skipped, $module isn't in $dir"
        else
            echo "$(date -u +%H:%M) $name: skipped, $module isn't in $dir" | tee -a "$summary"
        fi
        return 0
    fi
    script=$(pre_script_of "$dir" "$task")
    args=("$target" "${extra[@]}" --model "$model" --controller "$controller")
    [ "$keep_models" = true ] && args+=(--keep-models)
    local has_marker=false item
    for item in "${extra[@]}"; do
        [ "$item" = "-m" ] && has_marker=true
    done
    [ "$has_marker" = false ] && args+=("${marker[@]}")

    if [ "$dry_run" = true ]; then
        local shown
        printf -v shown '%q ' "${args[@]}"
        echo "$name"
        echo "  dir: $dir"
        echo "  pre-script: ${script:-none}"
        echo "  model: $controller:$model"
        echo "  command: tox run -e integration -- ${shown% }"
        echo "  log: $log"
        return 0
    fi

    {
        echo "=== $(date -u +%FT%TZ) $name"
        echo "=== dir: $dir; model: $controller:$model; pre-script: ${script:-none}"
    } > "$log"
    local start rc result minutes
    start=$(date +%s)
    rc=0
    if [ -n "$script" ]; then
        (cd "$dir" && bash "$script") >> "$log" 2>&1 || rc=$?
    fi
    if [ "$rc" -ne 0 ]; then
        result="pre-script $script failed"
    else
        local exists=false
        juju show-model "$controller:$model" > /dev/null 2>&1 && exists=true
        if [ "$exists" = true ] && [ "$reuse_model" != true ]; then
            juju switch "$controller:controller" > /dev/null 2>&1
            destroy_model "$controller:$model" >> "$log" 2>&1
            exists=false
        fi
        {
            [ "$exists" = true ] || juju add-model "$model" --controller "$controller"
            juju switch "$controller:$model"
            (cd "$dir" && timeout "$timeout_s" tox run -e integration -- "${args[@]}")
        } >> "$log" 2>&1
        rc=$?
        result=$(sed -E 's/\x1b\[[0-9;]*m//g' "$log" | grep -E '^=+ .* in [0-9.]+s' | tail -1 |
            sed -E 's/^=+ //; s/ =+$//')
        [ "$rc" -eq 124 ] && result="timed out after ${timeout_s}s"
    fi
    minutes=$((($(date +%s) - start) / 60))
    echo "$(date -u +%H:%M) $name: exit=$rc, $minutes min, ${result:-no pytest summary}," \
        "log $(basename "$log")" | tee -a "$summary"
    if [ "$keep_models" != true ]; then
        juju switch "$controller:controller" > /dev/null 2>&1
        juju show-model "$controller:$model" > /dev/null 2>&1 &&
            destroy_model "$controller:$model" >> "$log" 2>&1
        juju show-model "$lxd_controller:$model" > /dev/null 2>&1 &&
            destroy_model "$lxd_controller:$model" >> "$log" 2>&1
    fi
    [ "$rc" -eq 0 ] || failures=$((failures + 1))
    return 0
}

if [ "$dry_run" != true ]; then
    {
        echo "Started $(date -u +%FT%TZ) in $repo${compare_dir:+, base $compare_dir}"
        echo "Juju $juju_version${marker[*]:+, pytest ${marker[*]}}"
    } > "$summary"
fi
for iteration in $(seq 1 "$repeat"); do
    for case_string in "${cases[@]}"; do
        if [ -n "$compare_dir" ]; then
            run_case "$compare_dir" base "$iteration" "$case_string"
            run_case "$repo" branch "$iteration" "$case_string"
        else
            run_case "$repo" "" "$iteration" "$case_string"
        fi
    done
done
[ "$dry_run" = true ] && exit 0

if [ -n "$original_model" ]; then
    # --model may have destroyed the model that was current before the run.
    if [ -n "$fixed_model" ] && [ "${original_model##*/}" = "$fixed_model" ] &&
        ! juju show-model "$original_model" > /dev/null 2>&1; then
        juju add-model "$fixed_model" --controller "${original_model%%:*}" > /dev/null 2>&1
    fi
    juju switch "$original_model" > /dev/null 2>&1
fi
echo "Done $(date -u +%FT%TZ): $failures failed run(s)" | tee -a "$summary"
echo "Summary: $summary"
[ "$failures" -eq 0 ]
