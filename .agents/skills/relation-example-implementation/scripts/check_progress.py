#!/usr/bin/env python3
# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml"]
# ///
"""Report how far a paas-charm relation is wired into each framework's example.

Run it from the root of a paas-charm checkout, or pass --repo. It reads the source
tree, the plan file build/relation-example/<relation>.yaml and the status file next
to it. It doesn't import paas-charm or run any test.

For the library, it reports the relation class, whether the relation reads
paas-config.yaml, and the relation's unit tests. For each framework, it reports
whether the charm registers the relation, the example charm declares the
endpoint, paas-config.yaml has the section and is packed, the sample app has a
status endpoint, and charm-level and Juju-level tests cover the framework.

It ends with the workflow's tasks: which are done, what the main agent does
next, and which worker tasks are ready, with their briefs. A task is done or
ready only when every task that it needs is done, so work in the tree doesn't
release later tasks before the approvals that come first. Gates that the tree
can't show, such as the user's approvals, are recorded with --mark. The gates
checks, new-module and affected also record the tree's state, so a later code
change resets them.

Exit codes: 0 report printed, 1 no implementation found for the relation,
2 invalid arguments or not a paas-charm checkout.
"""

from __future__ import annotations

import argparse
import ast
import datetime
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - depends on the interpreter
    sys.stderr.write(
        "error: PyYAML is required. Run the script with `uv run` instead of `python3`, or with "
        "the repository's .tox/unit/bin/python.\n"
    )
    sys.exit(2)


@dataclass(frozen=True)
class Framework:
    """Where a framework's pieces live in the paas-charm repository."""

    key: str
    src: str  # src/paas_charm/<src>/charm.py
    example: str  # examples/<example>/charm
    app: str  # sample app deployed by the Juju fixture
    unit_class: str | None  # example charm class used in tests/unit/conftest.py
    unit_dir: str | None  # tests/unit/<unit_dir>
    context_fixture: str | None  # framework-specific ops.testing context fixture
    service: str  # Pebble service name
    fixture: str  # Juju-level app fixture
    port: int


FRAMEWORKS = {
    "flask": Framework(
        "flask",
        "flask",
        "flask",
        "examples/flask/test_rock",
        "FlaskCharm",
        "flask",
        "flask_context",
        "flask",
        "flask_app",
        8000,
    ),
    "django": Framework(
        "django",
        "django",
        "django",
        "examples/django/django_app",
        "DjangoCharm",
        "django",
        "django_context",
        "django",
        "django_app",
        8000,
    ),
    "fastapi": Framework(
        "fastapi",
        "fastapi",
        "fastapi",
        "examples/fastapi/fastapi_app",
        "FastAPICharm",
        "fastapi",
        "fastapi_context",
        "fastapi",
        "fastapi_app",
        8000,
    ),
    "go": Framework(
        "go",
        "go",
        "go",
        "examples/go/go_app",
        "GoCharm",
        "go",
        "go_context",
        "go",
        "go_app",
        8080,
    ),
    "expressjs": Framework(
        "expressjs",
        "expressjs",
        "expressjs",
        "examples/expressjs/app",
        "ExpressJSCharm",
        "expressjs",
        "expressjs_context",
        "expressjs",
        "expressjs_app",
        8080,
    ),
    "springboot": Framework(
        "springboot",
        "springboot",
        "springboot",
        "examples/springboot/spring-boot_app",
        "SpringBootCharm",
        "springboot",
        "springboot_context",
        "spring-boot",
        "spring_boot_app",
        8080,
    ),
    "flask-minimal": Framework(
        "flask-minimal",
        "flask",
        "flask-minimal",
        "examples/flask-minimal/flask_minimal_app",
        None,
        None,
        None,
        "flask",
        "flask_minimal_app",
        8000,
    ),
}
DEFAULT_FRAMEWORKS = [key for key in FRAMEWORKS if key != "flask-minimal"]
ALIASES = {
    "spring-boot": "springboot",
    "spring": "springboot",
    "express": "expressjs",
    "express.js": "expressjs",
    "golang": "go",
    "fast-api": "fastapi",
    "flaskminimal": "flask-minimal",
}
APP_SUFFIXES = {".py", ".go", ".js", ".ts", ".java"}
SKIPPED_DIRS = {"node_modules", "target", ".venv", "venv", "__pycache__", "build", "dist", ".git"}
SKILL_DIR = Path(__file__).resolve().parent.parent
PLAN_DIR = Path("build/relation-example")
# Gates record what the tree can't show. The fresh ones are only valid for the tree they ran on.
GATES = ("plan", "pilot", "checks", "review", "new-module", "modules", "affected", "report")
FRESH_GATES = {"checks", "new-module", "affected"}


@dataclass
class ClassInfo:
    """A class defined under src/paas_charm."""

    name: str
    path: str
    bases: list[str]
    relation_name: str | None = None
    builtin_relations: list[str] | None = None


@dataclass
class LibraryReport:
    """Library-level facts about the relation."""

    kind: str  # "built-in", "wired" or "missing"
    classes: dict[str, str] = field(default_factory=dict)  # class name -> path
    wired_in: str | None = None
    reads_paas_config: bool = False
    paas_config_field: bool = False
    conftest_patches: list[str] = field(default_factory=list)
    missing_conftest_patches: list[str] = field(default_factory=list)
    relation_unit_tests: list[str] = field(default_factory=list)
    juju_module: str = ""
    juju_module_exists: bool = False
    pre_script: str | None = None
    changelog_mentions: bool = False


@dataclass
class FrameworkReport:
    """Example-level facts about the relation for one framework."""

    framework: str
    registered: str | None
    endpoint: dict | None
    paas_config_file: bool
    paas_config_section: bool | None  # None when the relation doesn't read paas-config.yaml
    packs_paas_config: bool
    app_endpoint_files: list[str]
    charm_level_tests: list[str]
    juju_test: bool


@dataclass
class Task:
    """A workflow task, its owner, its briefs and its state."""

    name: str
    owner: str  # "main" or "worker"
    briefs: list[str]
    needs: list[str]
    done: bool
    detail: str
    gate: bool = False  # done comes from a --mark instead of the tree
    state: str = "waiting"  # done, ready or waiting
    waits_for: list[str] = field(default_factory=list)  # the needs that aren't done


def normalize_frameworks(values: list[str]) -> list[str]:
    """Return canonical framework keys, or exit with an error for unknown names."""
    keys = []
    for raw in values:
        for item in raw.split(","):
            name = item.strip().lower().replace(" ", "-").replace("_", "-")
            if not name:
                continue
            name = ALIASES.get(name, name)
            if name not in FRAMEWORKS:
                sys.stderr.write(
                    f"error: unknown framework {item!r}. Valid names: {', '.join(FRAMEWORKS)}\n"
                )
                sys.exit(2)
            if name not in keys:
                keys.append(name)
    return keys


def _target_names(node: ast.stmt) -> list[str]:
    if isinstance(node, ast.Assign):
        return [target.id for target in node.targets if isinstance(target, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def scan_classes(repo: Path) -> list[ClassInfo]:
    """Index the classes defined under src/paas_charm."""
    trees = {
        path: ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for path in sorted((repo / "src/paas_charm").rglob("*.py"))
    }
    # Module-level string constants, such as OPENSEARCH_RELATION_NAME = "opensearch".
    constants: dict[str, str] = {}
    for tree in trees.values():
        for node in tree.body:
            value = getattr(node, "value", None)
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                for name in _target_names(node):
                    constants.setdefault(name, value.value)
    classes = []
    for path, tree in trees.items():
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            info = ClassInfo(
                name=node.name,
                path=str(path.relative_to(repo)),
                bases=[_base_name(base) for base in node.bases],
            )
            for stmt in node.body:
                value = getattr(stmt, "value", None)
                for name in _target_names(stmt):
                    if name == "relation_name":
                        if isinstance(value, ast.Constant) and isinstance(value.value, str):
                            info.relation_name = value.value
                        elif isinstance(value, ast.Name):
                            info.relation_name = constants.get(value.id)
                    if name == "builtin_relations" and isinstance(value, ast.List):
                        info.builtin_relations = [_base_name(elt) for elt in value.elts]
            classes.append(info)
    return classes


def effective_relation_name(name: str, by_name: dict[str, ClassInfo]) -> str | None:
    """Return the relation_name of a class, following its bases."""
    seen = set()
    queue = [name]
    while queue:
        current = queue.pop(0)
        if current in seen or current not in by_name:
            continue
        seen.add(current)
        info = by_name[current]
        if info.relation_name:
            return info.relation_name
        queue.extend(info.bases)
    return None


def effective_builtin_relations(
    framework: Framework, classes: list[ClassInfo], by_name: dict[str, ClassInfo]
) -> list[str] | None:
    """Return the builtin_relations list that a framework's Charm class uses."""
    charm_path = f"src/paas_charm/{framework.src}/charm.py"
    start = next((c for c in classes if c.path == charm_path and c.name == "Charm"), None)
    if start is None:
        return None
    seen = set()
    queue = [start]
    while queue:
        info = queue.pop(0)
        if (info.path, info.name) in seen:
            continue
        seen.add((info.path, info.name))
        if info.builtin_relations is not None:
            return info.builtin_relations
        queue.extend(by_name[base] for base in info.bases if base in by_name and base != "Charm")
    return None


def wired_location(repo: Path, relation: str) -> str | None:
    """Return where PaasCharm wires a relation directly, if it does."""
    charm_py = (repo / "src/paas_charm/charm.py").read_text(encoding="utf-8")
    if re.search(rf"[\"']{re.escape(relation)}[\"']\s+in\s+requires", charm_py):
        return "src/paas_charm/charm.py (PaasCharm.__init__)"
    if relation == "ingress" and "IngressPerAppRequirer" in charm_py:
        return "src/paas_charm/charm.py (PaasCharm.__init__)"
    databases = repo / "src/paas_charm/databases.py"
    if databases.exists():
        tree = ast.parse(databases.read_text(encoding="utf-8"))
        for node in tree.body:
            value = getattr(node, "value", None)
            if "SUPPORTED_DB_INTERFACES" in _target_names(node) and isinstance(value, ast.Dict):
                names = {v.value for v in value.values if isinstance(v, ast.Constant)}
                if relation in names:
                    return "src/paas_charm/databases.py (make_database_requirers)"
    return None


def load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def packs_paas_config(charmcraft: dict) -> bool:
    for part in (charmcraft.get("parts") or {}).values():
        if not isinstance(part, dict):
            continue
        for key in ("stage", "prime"):
            if "paas-config.yaml" in (part.get(key) or []):
                return True
    return False


def find_app_endpoint(repo: Path, app_dir: str, relation: str, endpoint_path: str) -> list[str]:
    """Return sample-app files that seem to serve the relation's endpoint."""
    root = repo / app_dir
    if not root.exists():
        return []
    path_re = re.escape(endpoint_path.strip("/"))
    direct = re.compile(rf"[\"']/?{path_re}/?[\"']")
    prefix, _, rest = endpoint_path.strip("/").partition("/")
    # Spring Boot controllers split the path: @RequestMapping("/x") and @GetMapping("/status").
    spring = re.compile(rf"@RequestMapping\(\s*(value\s*=\s*)?\"/{re.escape(prefix)}\"")
    # ExpressJS mounts a router on the prefix: app.use("/x", xRouter).
    express_router = re.compile(rf"app\.use\(\s*[\"']/{re.escape(prefix)}[\"']")
    # ExpressJS routes/index.js serves /:dbType/status and branches on the type.
    express_dynamic = re.compile(rf"===\s*[\"']{re.escape(relation)}[\"']")
    default_path = endpoint_path.strip("/") == f"{relation}/status"
    found = []
    for path in sorted(root.rglob("*")):
        if path.suffix not in APP_SUFFIXES or not path.is_file():
            continue
        if SKIPPED_DIRS.intersection(path.relative_to(root).parts):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if (
            direct.search(text)
            or (rest and spring.search(text) and f'"/{rest}"' in text)
            or (rest and express_router.search(text))
            or (default_path and express_dynamic.search(text) and "/:dbType/status" in text)
        ):
            found.append(str(path.relative_to(repo)))
    return found


class _Module:
    """A Python module of the checkout, with its top-level definitions and imports."""

    def __init__(self, path: Path) -> None:
        text = path.read_text(encoding="utf-8")
        self.lines = text.splitlines()
        self.tree = ast.parse(text, filename=str(path))
        self.definitions: dict[str, ast.stmt] = {}
        self.imports: dict[str, tuple[Path, str]] = {}
        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.definitions[node.name] = node
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    for name in ast.walk(target):
                        if isinstance(name, ast.Name):
                            self.definitions[name.id] = node
            elif isinstance(node, ast.ImportFrom) and (source := _imported_file(path, node)):
                for alias in node.names:
                    self.imports[alias.asname or alias.name] = (source, alias.name)

    def source(self, node: ast.stmt) -> str:
        """Return the source of a top-level statement, with its decorators."""
        decorators = getattr(node, "decorator_list", [])
        start = min([node.lineno] + [d.lineno for d in decorators]) - 1
        return "\n".join(self.lines[start : node.end_lineno])


def _imported_file(path: Path, node: ast.ImportFrom) -> Path | None:
    """Return the checkout file of the module in `from <module> import ...`, if there's one."""
    parts = node.module.split(".") if node.module else []
    if not parts or node.level > len(path.parents):
        return None
    bases = [path.parents[node.level - 1]] if node.level else list(path.parents)
    for base in bases:
        candidate = base.joinpath(*parts).with_suffix(".py")
        if candidate.is_file():
            return candidate
    return None


def _test_sources(path: Path) -> list[tuple[str, str]]:
    """Return (name, source) for each top-level test function.

    The source has the decorators, and the definitions that the test refers to, directly or
    through each other: module-level assignments and functions, also when they're imported from
    another module of the checkout. Examples are a shared list of parametrized charm classes, or
    a helper that creates the relation.
    """
    modules: dict[Path, _Module] = {}

    def module(file: Path) -> _Module:
        if file not in modules:
            modules[file] = _Module(file)
        return modules[file]

    def lookup(mod: _Module, name: str, depth: int = 0) -> tuple[_Module, ast.stmt] | None:
        if name in mod.definitions:
            return mod, mod.definitions[name]
        if name in mod.imports and depth < 5:
            file, original = mod.imports[name]
            try:
                return lookup(module(file), original, depth + 1)
            except (OSError, SyntaxError, UnicodeDecodeError):
                return None
        return None

    def with_references(mod: _Module, node: ast.stmt) -> str:
        sources, seen, pending = [mod.source(node)], {id(node)}, [(mod, node)]
        while pending:
            current_mod, current = pending.pop()
            for name in ast.walk(current):
                if not isinstance(name, ast.Name):
                    continue
                found = lookup(current_mod, name.id)
                if found and id(found[1]) not in seen:
                    seen.add(id(found[1]))
                    sources.append(found[0].source(found[1]))
                    pending.append(found)
        return "\n".join(sources)

    test_module = module(path)
    return [
        (node.name, with_references(test_module, node))
        for node in test_module.tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    ]


def find_charm_level_tests(repo: Path, framework: Framework, relation: str) -> list[str]:
    """Return charm-level tests that relate the framework's charm to the relation."""
    # testing.Relation(endpoint="x"), testing.Relation("x", ...) or a helper like _relation("x").
    endpoint = re.compile(
        rf"(endpoint\s*=\s*|Relation\(\s*|_relation\(\s*)[\"']{re.escape(relation)}[\"']"
    )
    found = []
    general = repo / "tests/unit/general"
    if framework.unit_class and general.exists():
        for path in sorted(general.glob("test_*.py")):
            for name, source in _test_sources(path):
                if endpoint.search(source) and (
                    re.search(rf"\b{framework.unit_class}\b", source)
                    or (framework.context_fixture and framework.context_fixture in source)
                ):
                    found.append(f"{path.relative_to(repo)}::{name}")
    if framework.unit_dir:
        for path in sorted((repo / "tests/unit" / framework.unit_dir).glob("test_*.py")):
            for name, source in _test_sources(path):
                if endpoint.search(source):
                    found.append(f"{path.relative_to(repo)}::{name}")
    return found


def missing_charm_tests(repo: Path, planned: list) -> list[str]:
    """Return the plan's charm-level test cases that the tree doesn't have.

    Each entry names a test as `<file>::<function>`, and optionally the `id` of the case that
    the change adds to the function's parameters.
    """
    missing = []
    for entry in planned or []:
        target = str(entry.get("test", "")) if isinstance(entry, dict) else str(entry)
        file_name, _, function = target.partition("::")
        path = repo / file_name
        text = path.read_text(encoding="utf-8") if file_name and path.is_file() else ""
        case_id = entry.get("id") if isinstance(entry, dict) else None
        if not re.search(rf"^\s*def {re.escape(function)}\(", text, re.M) or (
            case_id and not re.search(rf"id=[\"']{re.escape(str(case_id))}[\"']", text)
        ):
            missing.append(f"{target}[{case_id}]" if case_id else target)
    return missing


def unreleased_changelog(repo: Path) -> str:
    path = repo / "docs/changelog.md"
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8")
    match = re.search(r"^## \[Unreleased\]\s*$(.*?)(?=^## )", text, re.M | re.S)
    return match.group(1) if match else ""


def shipped_changes(repo: Path, base: str) -> list[str]:
    """Return the files that paas-charm ships and that differ from the base, committed or not."""
    paths = ["--", "src/paas_charm", "pyproject.toml"]

    def git(*args: str) -> list[str]:
        result = subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
        )
        return [line for line in result.stdout.splitlines() if line]

    base_ref = base if git("rev-parse", "--verify", "--quiet", base) else "main"
    merge_base = git("merge-base", base_ref, "HEAD")
    changed = git("diff", "--name-only", merge_base[0] if merge_base else base_ref, *paths)
    return sorted({*changed, *git("ls-files", "--others", "--exclude-standard", *paths)})


def build_library_report(
    repo: Path,
    relation: str,
    classes: list[ClassInfo],
    by_name: dict[str, ClassInfo],
    juju_module: str | None,
) -> LibraryReport:
    matching = {
        c.name: c.path for c in classes if effective_relation_name(c.name, by_name) == relation
    }
    wired = None if matching else wired_location(repo, relation)
    report = LibraryReport(kind="built-in" if matching else ("wired" if wired else "missing"))
    report.classes = matching
    report.wired_in = wired
    modules = sorted(set(matching.values()))
    conftest = repo / "tests/unit/conftest.py"
    conftest_text = conftest.read_text(encoding="utf-8") if conftest.exists() else ""
    for module in modules:
        if "read_paas_config(" in (repo / module).read_text(encoding="utf-8"):
            report.reads_paas_config = True
            dotted = module.removeprefix("src/").removesuffix(".py").replace("/", ".")
            target = f"{dotted}.read_paas_config"
            if target in conftest_text:
                report.conftest_patches.append(target)
            else:
                report.missing_conftest_patches.append(target)
    paas_config = repo / "src/paas_charm/paas_config.py"
    if paas_config.exists():
        tree = ast.parse(paas_config.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == "PaasConfig":
                fields = {name for stmt in node.body for name in _target_names(stmt)}
                report.paas_config_field = relation.replace("-", "_") in fields
    stems = {Path(m).stem for m in modules if not m.startswith("src/paas_charm/springboot/")}
    stems.add(relation.replace("-", "_"))
    for stem in sorted(stems):
        path = repo / f"tests/unit/general/test_{stem}.py"
        if path.exists():
            report.relation_unit_tests.append(str(path.relative_to(repo)))
    module_name = f"test_{relation.replace('-', '_')}"
    report.juju_module = juju_module or f"tests/integration/integrations/{module_name}.py"
    report.juju_module_exists = (repo / report.juju_module).exists()
    spread = repo / "spread.yaml"
    module_path = Path(report.juju_module)
    if spread.exists() and module_path.is_relative_to("tests/integration"):
        # Spread names a task after the module path below tests/integration, with "_" for "/".
        task = module_path.relative_to("tests/integration").with_suffix("").as_posix()
        match = re.search(
            rf"^\s*PRE_SCRIPT/{re.escape(task.replace('/', '_'))}:\s*(\S+)",
            spread.read_text(encoding="utf-8"),
            re.M,
        )
        report.pre_script = match.group(1) if match else None
    report.changelog_mentions = relation.lower() in unreleased_changelog(repo).lower()
    return report


def build_framework_report(
    repo: Path,
    framework: Framework,
    relation: str,
    library: LibraryReport,
    classes: list[ClassInfo],
    by_name: dict[str, ClassInfo],
    endpoint_path: str,
) -> FrameworkReport:
    if library.kind == "wired":
        registered: str | None = "wired"
    else:
        builtin = effective_builtin_relations(framework, classes, by_name) or []
        registered = next(
            (name for name in builtin if effective_relation_name(name, by_name) == relation),
            None,
        )
    charm_dir = repo / "examples" / framework.example / "charm"
    charmcraft = load_yaml(charm_dir / "charmcraft.yaml")
    endpoint = (charmcraft.get("requires") or {}).get(relation)
    if isinstance(endpoint, dict):
        endpoint = {
            "interface": endpoint.get("interface"),
            "optional": endpoint.get("optional"),
            "limit": endpoint.get("limit"),
        }
    else:
        endpoint = None
    paas_config_path = charm_dir / "paas-config.yaml"
    section = None
    if library.reads_paas_config or library.paas_config_field:
        paas_config = load_yaml(paas_config_path)
        names = {relation, relation.replace("-", "_")}
        relations = paas_config.get("relations") or {}
        section = any(name in paas_config or name in relations for name in names)
    juju_test = False
    if library.juju_module_exists:
        text = (repo / library.juju_module).read_text(encoding="utf-8")
        juju_test = re.search(rf"[\"']{framework.fixture}[\"']", text) is not None
    return FrameworkReport(
        framework=framework.key,
        registered=registered,
        endpoint=endpoint,
        paas_config_file=paas_config_path.exists(),
        paas_config_section=section,
        packs_paas_config=packs_paas_config(charmcraft),
        app_endpoint_files=find_app_endpoint(repo, framework.app, relation, endpoint_path),
        charm_level_tests=find_charm_level_tests(repo, framework, relation),
        juju_test=juju_test,
    )


def plan_file(repo: Path, relation: str) -> Path:
    """Return the path of the relation's plan file."""
    return repo / PLAN_DIR / f"{relation}.yaml"


def status_file(repo: Path, relation: str) -> Path:
    """Return the path of the relation's status file, which this script writes."""
    return repo / PLAN_DIR / f"{relation}.status.yaml"


def load_plan(path: Path) -> dict:
    """Read the plan file, or exit with an error if it isn't a YAML mapping."""
    try:
        return load_yaml(path)
    except yaml.YAMLError as exc:
        sys.stderr.write(f"error: {path} isn't valid YAML: {exc}\n")
        sys.exit(2)


def save_status(path: Path, status: dict) -> None:
    """Write the status file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    header = "# Written by check_progress.py. Change it with --mark, --unmark and --attempt.\n"
    path.write_text(header + yaml.safe_dump(status, sort_keys=False), encoding="utf-8")


def tree_fingerprint(repo: Path) -> str:
    """Hash HEAD, uncommitted changes and untracked files, leaving out documentation."""
    exclude = ["--", ".", ":(exclude)docs", ":(exclude)*.md"]

    def git(*args: str) -> bytes:
        result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
        return result.stdout

    digest = hashlib.sha256(git("rev-parse", "HEAD"))
    digest.update(git("diff", "HEAD", "--binary", *exclude))
    untracked = git("ls-files", "--others", "--exclude-standard", "-z", *exclude).split(b"\0")
    for name in sorted(n for n in untracked if n):
        digest.update(name)
        path = repo / name.decode()
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def gate_state(status: dict, gate: str, fingerprint: str) -> tuple[bool, str]:
    """Return whether a gate holds, and a description."""
    entry = (status.get("gates") or {}).get(gate)
    if not entry:
        return False, ""
    if gate in FRESH_GATES and entry.get("tree") != fingerprint:
        return False, f"marked {entry.get('at')}, but the code changed since"
    return True, f"marked {entry.get('at')}"


def missing_pypi(repo: Path, requirement: str | None) -> list[str]:
    """Return the pyproject.toml files that lack the PyPI requirer library."""
    if not requirement:
        return []
    name = re.split(r"[=<>!~\[;\s]", requirement.strip(), maxsplit=1)[0].lower()
    files = [repo / "pyproject.toml", *sorted(repo.glob("examples/*/charm/pyproject.toml"))]
    pattern = re.compile(rf"[\"']{re.escape(name)}(?![\w.-])")
    return [
        str(path.relative_to(repo))
        for path in files
        if path.exists() and not pattern.search(path.read_text(encoding="utf-8").lower())
    ]


def framework_missing(report: FrameworkReport, library: LibraryReport) -> list[str]:
    """Return what the framework's example still lacks."""
    missing = []
    if report.framework == "springboot" and report.registered is None:
        missing.append("Spring Boot registration")
    if report.endpoint is None:
        missing.append("endpoint in charmcraft.yaml")
    if report.paas_config_section is False:
        missing.append("paas-config.yaml section")
    if (library.reads_paas_config or library.paas_config_field) and not report.packs_paas_config:
        missing.append("packing of paas-config.yaml")
    if not report.app_endpoint_files:
        missing.append("status endpoint in the sample app")
    return missing


def build_tasks(
    repo: Path,
    library: LibraryReport,
    reports: list[FrameworkReport],
    plan: dict,
    status: dict,
    fingerprint: str,
) -> list[Task]:
    """Return the workflow's tasks in order, with their states."""

    def refs(*names: str) -> list[str]:
        return [str(SKILL_DIR / "references" / name) for name in names]

    def gate_task(
        name: str, gate: str, owner: str, briefs: list[str], needs: list[str], action: str
    ) -> Task:
        holds, info = gate_state(status, gate, fingerprint)
        detail = info if holds else (f"{info}; " if info else "") + f"{action}, then --mark {gate}"
        return Task(name, owner, briefs, needs, holds, detail, gate=True)

    tasks = []
    plan_holds, plan_info = gate_state(status, "plan", fingerprint)
    if not plan:
        detail = f"write {PLAN_DIR}/<relation>.yaml, ask the user to approve it, then --mark plan"
    else:
        detail = plan_info if plan_holds else "ask the user to approve the plan, then --mark plan"
    tasks.append(
        Task("plan", "main", refs("plan.md"), [], bool(plan) and plan_holds, detail, True)
    )

    unregistered = [
        r.framework for r in reports if r.framework != "springboot" and not r.registered
    ]
    missing = []
    if unregistered:
        generic = [name for name, path in library.classes.items() if "/springboot/" not in path]
        missing.append(f"{', '.join(unregistered)} don't register {', '.join(generic) or 'it'}")
    if lacking := missing_pypi(repo, plan.get("pypi_requirer")):
        missing.append(f"the PyPI requirer library is missing from {', '.join(lacking)}")
    detail = "; ".join(missing) or "every generic target registers the relation"
    tasks.append(Task("register", "main", refs("plan.md"), ["plan"], not missing, detail))

    targets = [r.framework for r in reports]
    pilot = plan.get("pilot") if plan.get("pilot") in targets else None
    ordered = sorted(reports, key=lambda r: r.framework != pilot)
    for report in ordered:
        name = f"framework:{report.framework}"
        needs = ["register"] + (["pilot-review"] if pilot and report.framework != pilot else [])
        lacking = framework_missing(report, library)
        detail = ("the pilot; " if report.framework == pilot else "") + (
            f"missing: {', '.join(lacking)}" if lacking else "in place"
        )
        briefs = refs("worker.md", "task-framework.md", f"frameworks/{report.framework}.md")
        tasks.append(Task(name, "worker", briefs, needs, not lacking, detail))
        if report.framework == pilot:
            action = "show the user the pilot's diff and ask to approve it"
            tasks.append(gate_task("pilot-review", "pilot", "main", [], [name], action))

    missing = []
    if not library.juju_module_exists:
        missing.append(f"{library.juju_module} doesn't exist")
    elif uncovered := [r.framework for r in reports if not r.juju_test]:
        missing.append(f"no case for {', '.join(uncovered)}")
    host_setup = (plan.get("provider") or {}).get("host_setup")
    if host_setup and library.pre_script != host_setup:
        missing.append(f"spread.yaml doesn't run {host_setup} as the module's PRE_SCRIPT")
    detail = "; ".join(missing) or f"{library.juju_module} covers every target"
    briefs = refs("worker.md", "task-juju-test.md")
    tasks.append(Task("juju-test", "worker", briefs, ["register"], not missing, detail))

    planned_tests = plan.get("charm_tests")
    if planned_tests is None:
        missing = ["plan"]
        detail = "the plan has no approved charm_tests list"
    else:
        missing = missing_charm_tests(repo, planned_tests)
        detail = (
            f"missing: {', '.join(missing)}"
            if missing
            else f"the {len(planned_tests)} planned test cases are in place"
        )
    if library.missing_conftest_patches:
        missing.append("conftest")
        detail += f"; context_factory doesn't patch {', '.join(library.missing_conftest_patches)}"
    needs = [f"framework:{t}" for t in targets]
    briefs = refs("worker.md", "task-charm-tests.md")
    tasks.append(Task("charm-tests", "worker", briefs, needs, not missing, detail))

    tasks.append(
        gate_task(
            "checks",
            "checks",
            "worker",
            refs("worker.md", "task-checks.md"),
            ["charm-tests", "juju-test"],
            "run tox on the whole change and fix the failures",
        )
    )
    action = "show the user the changes and new tests, and ask to approve them"
    tasks.append(gate_task("review", "review", "main", [], ["checks"], action))
    action = "make the relation's Juju-level module pass in the VM"
    briefs = refs("worker.md", "task-vm.md")
    tasks.append(gate_task("new-module", "new-module", "worker", briefs, ["review"], action))
    action = "choose the affected modules, and ask the user to approve the list"
    tasks.append(
        gate_task("modules", "modules", "main", refs("modules.md"), ["new-module"], action)
    )
    action = "run the approved modules in the VM, and classify the failures"
    briefs = refs("modules.md", "task-triage.md")
    tasks.append(gate_task("affected", "affected", "main", briefs, ["modules"], action))
    shipped = shipped_changes(repo, plan.get("base") or "upstream/main")
    action = ("update the changelog, and report" if shipped else "report") + (
        "; examples and tests need no changelog entry"
    )
    finish = gate_task("finish", "report", "main", refs("finish.md"), ["affected"], action)
    if shipped and not library.changelog_mentions:
        finish.done = False
        finish.detail = "docs/changelog.md doesn't mention the relation; " + finish.detail
    tasks.append(finish)

    by_name = {task.name: task for task in tasks}
    for task in tasks:
        task.waits_for = [need for need in task.needs if by_name[need].state != "done"]
        if task.waits_for:
            task.state = "waiting"
        else:
            task.state = "done" if task.done else "ready"
    return tasks


def next_actions(library: LibraryReport, tasks: list[Task]) -> tuple[Task | None, list[Task]]:
    """Return the main agent's next task and the worker tasks that can start."""
    if library.kind == "missing":
        return None, []
    ready = [task for task in tasks if task.state == "ready"]
    main_task = next((task for task in ready if task.owner == "main"), None)
    return main_task, [task for task in ready if task.owner == "worker"]


def warnings_for(library: LibraryReport, reports: list[FrameworkReport]) -> list[str]:
    """Return things worth a look that don't block a step."""
    warnings = []
    for r in reports:
        if r.framework == "springboot" and library.kind == "built-in" and r.registered:
            if not r.registered.startswith("Spring"):
                warnings.append(
                    f"springboot registers the generic {r.registered}. Spring Boot apps usually "
                    "need Spring property names (references/frameworks/springboot.md)."
                )
        if r.endpoint and r.endpoint["optional"] is not True:
            warnings.append(f"{r.framework}: the endpoint isn't optional (optional: True).")
        if r.endpoint and r.endpoint["limit"] is None:
            warnings.append(f"{r.framework}: the endpoint has no limit.")
    interfaces = {r.endpoint["interface"] for r in reports if r.endpoint}
    if len(interfaces) > 1:
        warnings.append(f"The examples declare different interfaces: {sorted(interfaces)}.")
    return warnings


def _yes_no(value: bool | None) -> str:
    if value is None:
        return "-"
    return "yes" if value else "no"


def print_text(
    relation: str,
    endpoint_path: str,
    library: LibraryReport,
    reports: list[FrameworkReport],
    plan_line: str,
) -> None:
    print(f"Relation: {relation}")
    print(f"Plan: {plan_line}")
    if library.kind == "built-in":
        classes = ", ".join(f"{name} ({path})" for name, path in library.classes.items())
        print(f"Implementation: built-in relation: {classes}")
    elif library.kind == "wired":
        print(f"Implementation: wired directly in {library.wired_in}; every framework has it")
    else:
        print("Implementation: NOT FOUND (no CustomRelation with this relation_name, not wired)")
    print(f"Relation unit tests: {', '.join(library.relation_unit_tests) or 'none found'}")
    if library.reads_paas_config or library.paas_config_field:
        patches = library.conftest_patches + [
            f"{p} (MISSING)" for p in library.missing_conftest_patches
        ]
        print(
            "Reads paas-config.yaml: yes; PaasConfig field: "
            f"{_yes_no(library.paas_config_field)}; context_factory patches: "
            f"{', '.join(patches) or '-'}"
        )
    else:
        print("Reads paas-config.yaml: no")
    module = library.juju_module
    juju = module if library.juju_module_exists else f"{module} (missing)"
    print(f"Juju-level module: {juju}; spread.yaml PRE_SCRIPT: {library.pre_script or 'none'}")
    print(f"Changelog [Unreleased] mentions it: {_yes_no(library.changelog_mentions)}")
    print()
    header = [
        "Framework",
        "Registered",
        "Endpoint",
        "Section",
        "Packed",
        "App endpoint",
        "Charm tests",
        "Juju test",
    ]
    rows = []
    for r in reports:
        endpoint = "no"
        if r.endpoint:
            endpoint = (
                f"{r.endpoint['interface']} optional={r.endpoint['optional']} "
                f"limit={r.endpoint['limit']}"
            )
        packed = _yes_no(r.packs_paas_config) if r.paas_config_file else "no file"
        rows.append(
            [
                r.framework,
                r.registered or "no",
                endpoint,
                _yes_no(r.paas_config_section),
                packed,
                _yes_no(bool(r.app_endpoint_files)),
                str(len(r.charm_level_tests)),
                _yes_no(r.juju_test),
            ]
        )
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    for row in [header, *rows]:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())
    print(
        "\nSection: the example's paas-config.yaml has the relation's section (- when the "
        "relation\ndoesn't read paas-config.yaml). Packed: charmcraft.yaml packs "
        "paas-config.yaml. App endpoint:\nthe sample app serves "
        f"{endpoint_path}. Charm tests: ops.testing tests that relate this\nframework's charm "
        "to the endpoint. Juju test: the Juju-level module uses the framework's fixture."
    )
    print("\nDetails:")
    for r in reports:
        framework = FRAMEWORKS[r.framework]
        print(
            f"  {r.framework}: app {framework.app}, fixture {framework.fixture}, "
            f"port {framework.port}, service {framework.service}"
        )
        for path in r.app_endpoint_files:
            print(f"    endpoint: {path}")
        for test in r.charm_level_tests:
            print(f"    test: {test}")
    if warnings := warnings_for(library, reports):
        print("\nWarnings:")
        for warning in warnings:
            print(f"  - {warning}")


def print_tasks(
    tasks: list[Task], main_task: Task | None, workers: list[Task], attempts: dict
) -> None:
    """Print the tasks, then what the main agent and the workers can do next."""
    print("\nTasks:")
    width = max(len(task.name) for task in tasks)
    for task in tasks:
        waits = f"; waits for {', '.join(task.waits_for)}" if task.waits_for else ""
        print(f"  {task.state:<7}  {task.name:<{width}}  {task.owner:<6}  {task.detail}{waits}")
    if attempts:
        print("\nFailed attempts:")
        for failure, count in attempts.items():
            print(f"  {count}x {failure}")
    print()
    if main_task:
        brief = f" Read {main_task.briefs[0]}." if main_task.briefs else ""
        print(f"Next for you: {main_task.name}: {main_task.detail}.{brief}")
    elif all(task.state == "done" for task in tasks):
        print("Next for you: nothing. Every task is done.")
    elif workers:
        print("Next for you: start the ready workers below, unless they're running already.")
    else:
        print("Next for you: wait for the running workers, then run this check again.")
    if not workers:
        print("Ready for workers: none.")
        return
    print("Ready for workers:")
    for task in workers:
        print(f"  {task.name}: {task.detail}")
        print(f"    briefs: {' '.join(task.briefs)}")


def update_status(args: argparse.Namespace, repo: Path, relation: str) -> int:
    """Apply --mark, --unmark and --attempt to the status file."""
    path = status_file(repo, relation)
    status = load_plan(path)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    gates = status.setdefault("gates", {})
    if args.mark:
        if args.mark == "plan" and not plan_file(repo, relation).exists():
            sys.stderr.write(f"error: write {plan_file(repo, relation)} before marking it.\n")
            return 2
        entry = {"at": now}
        if args.mark in FRESH_GATES:
            entry["tree"] = tree_fingerprint(repo)
        gates[args.mark] = entry
        tree = f" for the current tree ({entry['tree']})" if "tree" in entry else ""
        print(f"Marked {args.mark} at {now}{tree}.")
    if args.unmark:
        gates.pop(args.unmark, None)
        print(f"Removed the {args.unmark} mark.")
    if args.attempt:
        attempts = status.setdefault("attempts", {})
        attempts[args.attempt] = int(attempts.get(args.attempt, 0)) + 1
        print(f"Attempt {attempts[args.attempt]} at: {args.attempt}")
    save_status(path, status)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--relation", help="Endpoint name, e.g. opensearch.")
    parser.add_argument(
        "--fingerprint",
        action="store_true",
        help="Print the tree's fingerprint, which --mark records, then exit. Needs no relation.",
    )
    parser.add_argument(
        "--frameworks",
        nargs="*",
        default=[],
        help="Target frameworks, comma or space separated. Default: the plan's frameworks, "
        "otherwise all but flask-minimal.",
    )
    parser.add_argument("--exclude", nargs="*", default=[], help="Frameworks to leave out.")
    parser.add_argument(
        "--endpoint",
        help="Path of the sample apps' check endpoint (default: the plan's endpoint, "
        "otherwise /<relation>/status).",
    )
    parser.add_argument(
        "--juju-module",
        help="Juju-level test module (default: the plan's juju_test.module, otherwise "
        "tests/integration/integrations/test_<relation>.py).",
    )
    parser.add_argument("--repo", default=".", help="paas-charm checkout (default: .).")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of a table.")
    parser.add_argument("--mark", choices=GATES, help="Record that a gate holds, then exit.")
    parser.add_argument("--unmark", choices=GATES, help="Remove a gate's record, then exit.")
    parser.add_argument(
        "--attempt",
        metavar="FAILURE",
        help="Count one more failed attempt at FAILURE, print the count, then exit.",
    )
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if not (repo / "src/paas_charm/charm.py").exists() or not (repo / "examples").is_dir():
        sys.stderr.write(f"error: {repo} isn't a paas-charm checkout (no src/paas_charm).\n")
        return 2
    if args.fingerprint:
        print(tree_fingerprint(repo))
        return 0
    relation = (args.relation or "").strip()
    if not relation:
        sys.stderr.write(
            "error: Please provide the relation name that you want to include in examples.\n"
        )
        return 2
    if args.mark or args.unmark or args.attempt:
        return update_status(args, repo, relation)

    plan_path = plan_file(repo, relation)
    plan = load_plan(plan_path)
    status = load_plan(status_file(repo, relation))
    endpoint_path = "/" + (args.endpoint or plan.get("endpoint") or f"/{relation}/status").strip(
        "/"
    )
    planned = plan.get("frameworks") or []
    targets = (
        normalize_frameworks(args.frameworks)
        or normalize_frameworks([str(key) for key in planned])
        or list(DEFAULT_FRAMEWORKS)
    )
    excluded = normalize_frameworks(args.exclude)
    targets = [key for key in targets if key not in excluded]
    if not targets:
        sys.stderr.write("error: no framework left after the exclusions.\n")
        return 2
    juju_module = args.juju_module or (plan.get("juju_test") or {}).get("module")

    classes = scan_classes(repo)
    by_name: dict[str, ClassInfo] = {}
    for info in classes:
        by_name.setdefault(info.name, info)
    library = build_library_report(repo, relation, classes, by_name, juju_module)
    reports = [
        build_framework_report(
            repo, FRAMEWORKS[key], relation, library, classes, by_name, endpoint_path
        )
        for key in targets
    ]
    fingerprint = tree_fingerprint(repo)
    tasks = build_tasks(repo, library, reports, plan, status, fingerprint)
    main_task, workers = next_actions(library, tasks)
    relative_plan = plan_path.relative_to(repo)
    if args.json:
        print(
            json.dumps(
                {
                    "relation": relation,
                    "frameworks": targets,
                    "endpoint_path": endpoint_path,
                    "plan_file": str(relative_plan) if plan else None,
                    "tree": fingerprint,
                    "library": asdict(library),
                    "examples": [asdict(r) for r in reports],
                    "warnings": warnings_for(library, reports),
                    "tasks": [asdict(task) for task in tasks],
                    "attempts": status.get("attempts") or {},
                    "next_main": main_task.name if main_task else None,
                    "ready_workers": [task.name for task in workers],
                },
                indent=2,
            )
        )
    else:
        pilot = f", pilot {plan['pilot']}" if plan.get("pilot") else ""
        plan_line = f"{relative_plan}{pilot}" if plan else f"none yet ({relative_plan})"
        print_text(relation, endpoint_path, library, reports, plan_line)
        if library.kind != "missing":
            print_tasks(tasks, main_task, workers, status.get("attempts") or {})
    if library.kind == "missing":
        sys.stderr.write(
            f"error: no implementation found for relation {relation!r}. Look for a "
            "CustomRelation subclass with this relation_name in src/paas_charm, or the endpoint "
            "name in PaasCharm.__init__. Stop and report.\n"
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
