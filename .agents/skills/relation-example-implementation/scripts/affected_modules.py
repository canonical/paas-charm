# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml"]
# ///
"""List the Juju-level test modules that a change can affect, and what they deploy.

It compares the tree (commits, staged and unstaged changes, and untracked files)
with the merge base of the base branch, and selects these modules:

- a changed test module;
- the modules that use a changed fixture or helper under tests/integration,
  directly or through other fixtures and helpers;
- the modules that deploy a changed rock (a sample app) or charm (an example
  charm), with the paths from artifacts.yaml;
- the modules that deploy a charm whose framework code changed in
  src/paas_charm; other changes in src/paas_charm affect every charm;
- the module of a spread.yaml PRE_SCRIPT that changed, or whose script changed.

With --modules, it reports on the given modules instead. It prints each module's
reasons and estimated duration, from the summaries in test-logs/ or from a
measured run, and the rocks and charms that the modules deploy.

Exit codes: 0 report printed, 2 invalid arguments or not a paas-charm checkout.
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import re
import statistics
import subprocess  # nosec B404
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - depends on the interpreter
    sys.stderr.write("error: PyYAML is required. Run the script with `uv run` instead.\n")
    sys.exit(2)

INTEGRATION = "tests/integration/"
# Seconds that pytest took per module on an 8-CPU, 16 GB multipass VM with Juju 4, 2026-11-24.
MEASURED_SECONDS = {
    "django/test_django.py": 464,
    "django/test_django_integrations.py": 253,
    "django/test_workers.py": 202,
    "expressjs/test_expressjs.py": 205,
    "fastapi/test_fastapi.py": 211,
    "flask/test_charm.py": 889,
    "flask/test_database.py": 243,
    "flask/test_db_migration.py": 196,
    "flask/test_flask_configs.py": 866,
    "flask/test_proxy.py": 54,
    "flask/test_temporal.py": 405,
    "flask/test_workers.py": 421,
    "general/test_config.py": 412,
    "general/test_non_root_db_migration.py": 456,
    "general/test_non_root_loki.py": 606,
    "go/test_go.py": 310,
    "integrations/test_grafana.py": 707,
    "integrations/test_http_proxy.py": 348,
    "integrations/test_ingress.py": 757,
    "integrations/test_loki.py": 1247,
    "integrations/test_minimal.py": 43,
    "integrations/test_mongodb.py": 368,
    "integrations/test_mysql.py": 236,
    "integrations/test_oauth.py": 2137,
    "integrations/test_openfga.py": 566,
    "integrations/test_opensearch.py": 653,
    "integrations/test_prometheus.py": 708,
    "integrations/test_rabbitmq.py": 672,
    "integrations/test_rabbitmq_machine.py": 396,
    "integrations/test_s3.py": 333,
    "integrations/test_saml.py": 300,  # an estimate: it failed after 91 s in that run
    "integrations/test_smtp.py": 743,
    "integrations/test_tracing.py": 949,
    "integrations/test_valkey.py": 434,
    "springboot/test_charm.py": 208,
    "springboot/test_spring_saml.py": 273,
}
DEFAULT_SECONDS = 600
RUN_OVERHEAD_SECONDS = 60  # model creation and the PRE_SCRIPT
BUILD_MINUTES_PER_ARTIFACT = 3
# Charms that run each framework package of src/paas_charm; other packages reach every charm.
FRAMEWORK_CHARMS = {
    "flask": ["flask-k8s", "flask-minimal-k8s"],
    "django": ["django-k8s"],
    "fastapi": ["fastapi-k8s"],
    "go": ["go-k8s"],
    "expressjs": ["expressjs-k8s"],
    "springboot": ["spring-boot-k8s"],
    "_gunicorn": ["flask-k8s", "flask-minimal-k8s", "django-k8s", "fastapi-k8s"],
}
ENVIRONMENT_FILES = {"tox.ini", "pyproject.toml", "uv.lock", "artifacts.yaml"}
SUMMARY_LINE = re.compile(
    r"^\d\d:\d\d (?:run \d+: )?(?:(?:base|branch) )?(?P<case>[^:\s]+\.py): exit=\d+,"
    r".* in (?P<seconds>[\d.]+)s"
)


class GitError(Exception):
    """A git command failed."""


@dataclass
class Symbol:
    """A top-level function, fixture, class or assignment in a test support file."""

    names: set[str]
    path: str
    start: int
    end: int
    refs: set[str]


@dataclass
class Module:
    """A Juju-level test module, what it deploys and why it's selected."""

    path: str
    rocks: set[str] = field(default_factory=set)
    charms: set[str] = field(default_factory=set)
    symbols: set[int] = field(default_factory=set)
    reasons: list[str] = field(default_factory=list)


def git(repo: Path, *args: str) -> str:
    """Run git in the repository and return its output."""
    result = subprocess.run(  # nosec B603 B607
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def default_base(repo: Path) -> str:
    """Return the first of upstream/main, main and origin/main that exists."""
    for candidate in ("upstream/main", "main", "origin/main"):
        try:
            git(repo, "rev-parse", "--verify", "--quiet", candidate)
            return candidate
        except GitError:
            continue
    return "main"


def changed_paths(repo: Path, base: str) -> dict[str, str]:
    """Return each changed path with its status: A, M, D or ? for untracked."""
    changes = {}
    for line in git(repo, "diff", "--name-status", "--no-renames", base).splitlines():
        status, _, path = line.partition("\t")
        changes[path] = status[0]
    for path in git(repo, "ls-files", "--others", "--exclude-standard").splitlines():
        changes[path] = "?"
    return changes


def changed_lines(repo: Path, base: str, path: str) -> set[int]:
    """Return the lines of the new file that a change touches, around deletions too."""
    lines: set[int] = set()
    diff = git(repo, "diff", "-U0", base, "--", path)
    for match in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        start, count = int(match.group(1)), int(match.group(2) or 1)
        lines.update(range(start, start + count) if count else (start, start + 1))
    return lines


def references(node: ast.AST) -> set[str]:
    """Return the names, attributes, string constants and arguments in a node."""
    refs = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            refs.add(child.id)
        elif isinstance(child, ast.Attribute):
            refs.add(child.attr)
        elif isinstance(child, ast.Constant) and isinstance(child.value, str):
            refs.add(child.value)
        elif isinstance(child, ast.arg):
            refs.add(child.arg)
    return refs


def fixture_name(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """Return the fixture name of a pytest fixture, or None for other functions."""
    for decorator in node.decorator_list:
        call = decorator if isinstance(decorator, ast.Call) else None
        target = call.func if call else decorator
        if getattr(target, "attr", getattr(target, "id", None)) != "fixture":
            continue
        for keyword in call.keywords if call else []:
            if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
                return str(keyword.value.value)
        return node.name
    return None


def parse_support(repo: Path) -> list[Symbol]:
    """Index the top-level symbols of the non-test Python files in tests/integration."""
    symbols = []
    for path in sorted((repo / INTEGRATION).rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        relative = str(path.relative_to(repo))
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        for node in tree.body:
            end = node.end_lineno or node.lineno
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                names = {node.name}
                if not isinstance(node, ast.ClassDef) and (fixture := fixture_name(node)):
                    names.add(fixture)
                symbols.append(Symbol(names, relative, start, end, references(node)))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = {t.id for t in targets if isinstance(t, ast.Name)}
                if names and node.value is not None:
                    refs = references(node.value)
                    symbols.append(Symbol(names, relative, node.lineno, end, refs))
    return symbols


def load_artifacts(repo: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Return the directory of each rock and each charm in artifacts.yaml."""
    data = yaml.safe_load((repo / "artifacts.yaml").read_text(encoding="utf-8")) or {}
    rocks = {r["name"]: str(Path(r["rockcraft-yaml"]).parent) for r in data.get("rocks") or []}
    charms = {c["name"]: str(Path(c["charmcraft-yaml"]).parent) for c in data.get("charms") or []}
    return rocks, charms


def visible_index(symbols: list[Symbol], module: str) -> dict[str, list[int]]:
    """Index the symbols that a module sees, the way pytest resolves fixtures.

    A module sees the conftest.py files in its directory and above, and the nearest
    definition of a name wins. Other support files, such as helpers.py, are imported, so
    every module sees them.
    """
    directory = str(Path(module).parent)
    index: dict[str, list[tuple[int, int]]] = {}
    for number, symbol in enumerate(symbols):
        depth = -1
        if Path(symbol.path).name == "conftest.py":
            scope = str(Path(symbol.path).parent)
            if directory != scope and not directory.startswith(scope + "/"):
                continue
            depth = scope.count("/")
        for name in symbol.names:
            index.setdefault(name, []).append((depth, number))
    resolved = {}
    for name, entries in index.items():
        nearest = max(depth for depth, _ in entries)
        resolved[name] = [n for depth, n in entries if depth == nearest or depth < 0]
    return resolved


def scan_modules(
    repo: Path, symbols: list[Symbol], rocks: dict[str, str], charms: dict[str, str]
) -> dict[str, Module]:
    """Return every test module with the symbols it reaches and the artifacts it deploys."""
    modules = {}
    for path in sorted((repo / INTEGRATION).rglob("test_*.py")):
        relative = str(path.relative_to(repo))
        index = visible_index(symbols, relative)
        strings = references(ast.parse(path.read_text(encoding="utf-8"), filename=relative))
        seen: set[int] = set()
        queue = [n for ref in strings for n in index.get(ref, [])]
        while queue:
            number = queue.pop()
            if number in seen:
                continue
            seen.add(number)
            for ref in symbols[number].refs:
                strings.add(ref)
                queue.extend(n for n in index.get(ref, []) if n not in seen)
        module = Module(relative, symbols=seen)
        for value in strings:
            if value in rocks:
                module.rocks.add(value)
            for candidate in (value, value.replace("-async", "") + "-k8s"):
                if candidate in charms:
                    module.charms.add(candidate)
            stripped = value.strip("/")
            module.charms.update(
                name for name, directory in charms.items() if stripped.endswith(directory)
            )
        modules[relative] = module
    return modules


def owner_artifact(
    path: str, rocks: dict[str, str], charms: dict[str, str]
) -> tuple[str, str] | None:
    """Return the charm or rock whose source holds a path; charms win over rocks."""
    for kind, artifacts in (("charm", charms), ("rock", rocks)):
        matches = [n for n, d in artifacts.items() if path.startswith(d.rstrip("/") + "/")]
        if matches:
            return kind, max(matches, key=lambda n: len(artifacts[n]))
    return None


def task_name(module: str) -> str:
    """Return the Spread task name of a module: its path below tests/integration, "_" for "/"."""
    return module.removeprefix(INTEGRATION).removesuffix(".py").replace("/", "_")


def pre_scripts(text: str) -> dict[str, str]:
    """Return the PRE_SCRIPT of each Spread task in spread.yaml."""
    data = yaml.safe_load(text) or {}
    scripts = {}
    for suite in (data.get("integration-suites") or {}).values():
        for key, value in ((suite or {}).get("environment") or {}).items():
            if str(key).startswith("PRE_SCRIPT/"):
                scripts[str(key).split("/", 1)[1]] = str(value)
    return scripts


def load_durations(repo: Path) -> dict[str, float]:
    """Return the seconds of each module: the median of local summaries, or the measured run."""
    seconds = {INTEGRATION + module: float(s) for module, s in MEASURED_SECONDS.items()}
    observed: dict[str, list[float]] = {}
    for log in sorted((repo / "test-logs").glob("*summary.log")):
        for line in log.read_text(encoding="utf-8", errors="ignore").splitlines():
            if match := SUMMARY_LINE.match(line):
                case = match.group("case")
                case = case if case.startswith(INTEGRATION) else INTEGRATION + case
                observed.setdefault(case, []).append(float(match.group("seconds")))
    seconds.update({case: statistics.median(values) for case, values in observed.items()})
    return seconds


def minutes(seconds: float) -> int:
    """Return the minutes of one run, with its overhead, rounded up."""
    return math.ceil((seconds + RUN_OVERHEAD_SECONDS) / 60)


@dataclass
class Selection:
    """The modules that a change affects, why, and what else changed."""

    modules: dict[str, Module]
    symbols: list[Symbol]
    changed_rocks: set[str] = field(default_factory=set)
    changed_charms: set[str] = field(default_factory=set)
    changed_symbols: set[int] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)
    uncovered: list[str] = field(default_factory=list)

    def add(self, path: str, reason: str) -> None:
        """Select a module for a reason."""
        if path in self.modules and reason not in self.modules[path].reasons:
            self.modules[path].reasons.append(reason)

    def support_file(self, repo: Path, base: str, path: str, status: str) -> None:
        """Record the symbols that changed in a fixture or helper file."""
        if status == "D":
            self.notes.append(f"{path} was deleted; check the modules that used it")
            return
        numbers = [n for n, symbol in enumerate(self.symbols) if symbol.path == path]
        if status in "A?":
            self.changed_symbols.update(numbers)
            return
        source = (repo / path).read_text(encoding="utf-8").splitlines()
        for line in sorted(changed_lines(repo, base, path)):
            hits = [n for n in numbers if self.symbols[n].start <= line <= self.symbols[n].end]
            self.changed_symbols.update(hits)
            text = source[line - 1].strip() if 0 < line <= len(source) else ""
            if hits or not text or text.startswith(("#", "import ", "from ")):
                continue
            scope = str(Path(path).parent) + "/"
            for module_path in self.modules:
                if module_path.startswith(scope):
                    self.add(module_path, f"module-level code changed in {path}")
            self.notes.append(f"{path}:{line} changed outside a function")

    def library(self, path: str, charms: dict[str, str]) -> None:
        """Select the modules that deploy a charm that runs the changed library code."""
        package = path.removeprefix("src/paas_charm/").split("/")[0]
        if package in FRAMEWORK_CHARMS:
            affected, reason = FRAMEWORK_CHARMS[package], f"paas-charm's {package} code changed"
        else:
            affected, reason = list(charms), "paas-charm's shared code changed"
        for module in self.modules.values():
            if module.charms.intersection(affected):
                self.add(module.path, reason)

    def spread(self, before: dict[str, str], now: dict[str, str]) -> None:
        """Select the modules whose PRE_SCRIPT entry changed in spread.yaml."""
        tasks = {task for task in set(before) | set(now) if before.get(task) != now.get(task)}
        for module_path in self.modules:
            if task_name(module_path) in tasks:
                self.add(module_path, "its PRE_SCRIPT in spread.yaml changed")
        if not tasks:
            self.notes.append("spread.yaml changed outside the PRE_SCRIPT entries")

    def finish(self) -> None:
        """Select the modules that deploy changed artifacts or use changed symbols."""
        for module in self.modules.values():
            hit = sorted(module.charms & self.changed_charms) + sorted(
                module.rocks & self.changed_rocks
            )
            if hit:
                self.add(module.path, f"deploys changed {', '.join(hit)}")
            if used := module.symbols & self.changed_symbols:
                names = sorted({name for n in used for name in self.symbols[n].names})
                more = " ..." if len(names) > 4 else ""
                self.add(module.path, f"uses changed {', '.join(names[:4])}{more}")


def select(
    repo: Path,
    base: str,
    selection: Selection,
    rocks: dict[str, str],
    charms: dict[str, str],
) -> dict[str, str]:
    """Select the modules that the change affects, and return the changed paths."""
    changes = changed_paths(repo, base)
    spread = repo / "spread.yaml"
    scripts_now = pre_scripts(spread.read_text(encoding="utf-8")) if spread.exists() else {}
    for path, status in sorted(changes.items()):
        owner = owner_artifact(path, rocks, charms)
        if path.startswith(INTEGRATION) and path.endswith(".py"):
            if Path(path).name.startswith("test_"):
                selection.add(path, "the module changed")
            else:
                selection.support_file(repo, base, path, status)
        elif owner:
            kind, name = owner
            (selection.changed_charms if kind == "charm" else selection.changed_rocks).add(name)
        elif path.startswith("src/paas_charm/"):
            selection.library(path, charms)
        elif path == "spread.yaml":
            old = git(repo, "show", f"{base}:spread.yaml") if status in "MD" else ""
            selection.spread(pre_scripts(old), scripts_now)
        elif path in scripts_now.values():
            for module_path in selection.modules:
                if scripts_now.get(task_name(module_path)) == path:
                    selection.add(module_path, f"its PRE_SCRIPT {path} changed")
        elif path in ENVIRONMENT_FILES or path.startswith("concierge-"):
            selection.notes.append(f"{path} changed: it can affect every module")
        else:
            selection.uncovered.append(path)
    selection.finish()
    return changes


@dataclass
class Row:
    """A selected module in the report."""

    path: str
    minutes: int
    reasons: list[str]


def print_report(
    base_ref: str,
    base: str,
    changes: dict[str, str] | None,
    rows: list[Row],
    needed: dict[str, list[str]],
    selection: Selection,
) -> None:
    """Print the report as text."""
    print(f"Base: {base_ref} (merge base {base[:8]})")
    if changes is not None:
        print(f"Changed files: {len(changes)}")
    if not rows:
        print("\nNo Juju-level module is affected.")
    else:
        total = sum(row.minutes for row in rows)
        print(f"\nModules to run: {len(rows)}, about {total // 60} h {total % 60} min")
        for row in rows:
            print(f"  {row.minutes:3d} min  {row.path}")
            print(f"           {'; '.join(row.reasons)}")
        print("\nRocks and charms that these modules deploy (* changed since the base):")
        changed = {"rocks": selection.changed_rocks, "charms": selection.changed_charms}
        for kind, names in needed.items():
            listed = ", ".join(f"{n}{'*' if n in changed[kind] else ''}" for n in names)
            print(f"  {kind}: {listed or 'none'}")
        count = sum(len(names) for names in needed.values())
        print(
            f"  Building all of them takes about {count * BUILD_MINUTES_PER_ARTIFACT} min; "
            "vm.sh build skips the ones that are up to date."
        )
    if selection.notes:
        print("\nNotes:")
        for note in selection.notes:
            print(f"  - {note}")
    if selection.uncovered:
        shown = ", ".join(selection.uncovered[:8]) + (
            " ..." if len(selection.uncovered) > 8 else ""
        )
        print(f"\nChanged files that no module covers ({len(selection.uncovered)}): {shown}")


def main() -> int:
    """Select the modules and print the report."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=".", help="paas-charm checkout (default: .).")
    parser.add_argument(
        "--base", help="Base branch (default: upstream/main, otherwise main or origin/main)."
    )
    parser.add_argument(
        "--modules", nargs="+", help="Report on these modules instead of selecting them."
    )
    parser.add_argument("--json", action="store_true", help="Print JSON.")
    parser.add_argument(
        "--print",
        choices=["modules", "build-args"],
        dest="print_only",
        help="Print only the module paths, or only vm.sh build arguments, one per line.",
    )
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if not (repo / INTEGRATION).is_dir() or not (repo / "artifacts.yaml").exists():
        sys.stderr.write(f"error: {repo} isn't a paas-charm checkout.\n")
        return 2
    rocks, charms = load_artifacts(repo)
    symbols = parse_support(repo)
    selection = Selection(scan_modules(repo, symbols, rocks, charms), symbols)
    base_ref = args.base or default_base(repo)
    try:
        base = git(repo, "merge-base", base_ref, "HEAD").strip()
        if args.modules:
            changes = None
            for requested in args.modules:
                path = requested.split("::")[0]
                if path not in selection.modules:
                    sys.stderr.write(f"error: {path} isn't a test module under {INTEGRATION}\n")
                    return 2
                selection.add(path, "requested")
            for path in changed_paths(repo, base):
                if owner := owner_artifact(path, rocks, charms):
                    kind, name = owner
                    target = (
                        selection.changed_charms if kind == "charm" else selection.changed_rocks
                    )
                    target.add(name)
        else:
            changes = select(repo, base, selection, rocks, charms)
    except GitError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    selected = [module for module in selection.modules.values() if module.reasons]
    needed = {
        "rocks": sorted({name for module in selected for name in module.rocks}),
        "charms": sorted({name for module in selected for name in module.charms}),
    }
    if args.print_only == "modules":
        print("\n".join(module.path for module in selected))
        return 0
    if args.print_only == "build-args":
        for kind, names in needed.items():
            for name in names:
                print(f"--{kind[:-1]}\n{name}")
        return 0

    durations = load_durations(repo)
    rows = [
        Row(m.path, minutes(durations.get(m.path, DEFAULT_SECONDS)), m.reasons) for m in selected
    ]
    if args.json:
        report = {
            "base": base_ref,
            "merge_base": base,
            "changed": changes,
            "modules": [asdict(row) for row in rows],
            "total_minutes": sum(row.minutes for row in rows),
            "artifacts": {
                "rocks": [
                    {"name": n, "changed": n in selection.changed_rocks} for n in needed["rocks"]
                ],
                "charms": [
                    {"name": n, "changed": n in selection.changed_charms} for n in needed["charms"]
                ],
            },
            "notes": selection.notes,
            "uncovered": selection.uncovered,
        }
        print(json.dumps(report, indent=2))
        return 0
    print_report(base_ref, base, changes, rows, needed, selection)
    return 0


if __name__ == "__main__":
    sys.exit(main())
