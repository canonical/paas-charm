# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml"]
# ///
"""Declare a relation endpoint in paas-charm's example charms.

For each framework, it edits examples/<framework>/charm:

- charmcraft.yaml: adds requires.<relation> with the interface, optional: True and
  limit: 1, adds the charm library to charm-libs, and, when it adds a
  paas-config.yaml section, adds a `config` part that packs paas-config.yaml.
- paas-config.yaml: adds the relation's section when the file lacks it, and
  creates the file if needed. When the file has a top-level key of the section
  already, such as `relations`, it adds the missing children under that key.

The values come from the options, otherwise from the plan file
build/relation-example/<relation>.yaml: interface, limit, charm_lib, and
frameworks.<framework>.paas_config or paas_config.

Edits copy each file's indentation and quoting and leave the other lines as they
are. Before writing, it parses the result and compares it with the expected data,
and validates paas-config.yaml with paas-charm's PaasConfig model when the
repository has .tox/unit.

Exit codes: 0 every framework is in place, 1 a framework failed, 2 invalid arguments.
"""

from __future__ import annotations

import argparse
import copy
import datetime
import difflib
import json
import re
import subprocess  # nosec B404
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_progress as cp  # noqa: E402  pylint: disable=wrong-import-position

yaml = cp.yaml
KEY_LINE = re.compile(r"^(?P<indent>\s*)(?P<key>[^\s#:'\"-][^:]*?):(\s|$)")
LIB_LINE = re.compile(r"^(?P<prefix>\s*)- lib:\s*(?P<lib>\S+)\s*$")
VALIDATOR = """
import json, pathlib, sys, types
src, root = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
relation_interfaces = json.loads(sys.argv[3])
package = types.ModuleType("paas_charm")
package.__path__ = [str(src / "paas_charm")]
sys.modules["paas_charm"] = package
try:
    from paas_charm.paas_config import read_paas_config
except ImportError as exc:
    print(f"cannot import paas_charm.paas_config: {exc}")
    sys.exit(3)
try:
    read_paas_config(relation_interfaces, root)
except Exception as exc:
    print(exc)
    sys.exit(1)
"""


class EditError(Exception):
    """An edit that the script can't make safely."""


def indent_of(line: str) -> int:
    """Return the number of leading spaces."""
    return len(line) - len(line.lstrip(" "))


def is_content(line: str) -> bool:
    """Return whether a line holds YAML content, not a blank or a comment."""
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#")


def find_block(lines: list[str], key: str) -> tuple[int, int] | None:
    """Return the line of a top-level key and the line after its block's last content."""
    pattern = re.compile(rf"^{re.escape(key)}:\s*(#.*)?$")
    start = next((i for i, line in enumerate(lines) if pattern.match(line)), None)
    if start is None:
        return None
    last = start
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if not line.strip() or line.startswith("#"):
            continue
        # A sequence may sit at the parent key's indentation, like "- lib: ..." under charm-libs.
        if indent_of(line) == 0 and not line.startswith("-"):
            break
        last = i
    return start, last + 1


def child_keys(lines: list[str], start: int, end: int) -> tuple[int, list[tuple[int, str]]]:
    """Return the indentation of a mapping block's keys, and each key with its line."""
    content = [i for i in range(start + 1, end) if is_content(lines[i])]
    if not content:
        return 2, []
    indent = indent_of(lines[content[0]])
    keys = []
    for i in content:
        match = KEY_LINE.match(lines[i])
        if match and indent_of(lines[i]) == indent:
            keys.append((i, match.group("key").strip()))
    return indent, keys


def deeper_indent(lines: list[str], start: int, end: int, indent: int) -> int:
    """Return the indentation of the first content line deeper than `indent`."""
    for i in range(start + 1, end):
        if is_content(lines[i]) and indent_of(lines[i]) > indent:
            return indent_of(lines[i])
    return indent + 2


def comment_start(lines: list[str], index: int, indent: int) -> int:
    """Return the first line of the comment block right above a key, or the key's line."""
    while index > 0:
        above = lines[index - 1]
        if above.strip().startswith("#") and indent_of(above) >= indent:
            index -= 1
        else:
            break
    return index


def add_requires(
    lines: list[str], relation: str, interface: str, limit: bool
) -> tuple[list[str], str]:
    """Return the lines with the endpoint added under requires, and where it went."""
    block = find_block(lines, "requires")
    if block is None:
        raise EditError("charmcraft.yaml has no top-level requires block")
    start, end = block
    indent, keys = child_keys(lines, start, end)
    grand = deeper_indent(lines, start, end, indent)
    true_literal = "True"
    for i in range(start + 1, end):
        match = re.match(r"^\s*optional:\s*(true|True|TRUE)\s*$", lines[i])
        if match:
            true_literal = match.group(1)
            break
    entry = [
        f"{' ' * indent}{relation}:",
        f"{' ' * grand}interface: {interface}",
        f"{' ' * grand}optional: {true_literal}",
    ]
    if limit:
        entry.append(f"{' ' * grand}limit: 1")
    names = [name for _, name in keys]
    following = next(((i, name) for i, name in keys if name > relation), None)
    if names == sorted(names) and following:
        position = comment_start(lines, following[0], indent)
        where = f"before {following[1]}, keeping the alphabetical order"
    else:
        position = end
        where = "at the end of requires"
    return lines[:position] + entry + lines[position:], where


def add_charm_lib(lines: list[str], lib: str, version: str) -> tuple[list[str], str, object]:
    """Return the lines with the library added to charm-libs, a note, and the parsed version."""
    block = find_block(lines, "charm-libs")
    if block is None:
        raise EditError(
            "charmcraft.yaml has no top-level charm-libs block; add the library by hand"
        )
    start, end = block
    items = [(i, m) for i in range(start + 1, end) if (m := LIB_LINE.match(lines[i]))]
    quote = '"'
    for i, _ in items:
        version_line = re.match(r"^\s*version:\s*(['\"]?)", lines[i + 1]) if i + 1 < end else None
        if version_line:
            quote = version_line.group(1)
    parsed = yaml.safe_load(f"v: {quote}{version}{quote}")["v"]
    for i, match in items:
        if match.group("lib") == lib:
            return lines, f"charm-libs already has {lib}", parsed
    prefix = items[-1][1].group("prefix") if items else "  "
    entry = [f"{prefix}- lib: {lib}", f"{prefix}  version: {quote}{version}{quote}"]
    return lines[:end] + entry + lines[end:], f"added {lib} {version} to charm-libs", parsed


def add_config_part(lines: list[str]) -> list[str]:
    """Return the lines with a `config` part that packs paas-config.yaml."""
    block = find_block(lines, "parts")
    if block is None:
        raise EditError("charmcraft.yaml has no top-level parts block")
    start, end = block
    indent, keys = child_keys(lines, start, end)
    if any(name == "config" for _, name in keys):
        raise EditError("a part named config exists but doesn't pack paas-config.yaml")
    key_indent = deeper_indent(lines, start, end, indent)
    item_indent = next(
        (indent_of(lines[i]) for i in range(start + 1, end) if lines[i].lstrip().startswith("- ")),
        key_indent + 2,
    )
    entry = [
        f"{' ' * indent}config:",
        f"{' ' * key_indent}plugin: dump",
        f"{' ' * key_indent}source: .",
        f"{' ' * key_indent}stage:",
        f"{' ' * item_indent}- paas-config.yaml",
    ]
    return lines[:end] + entry + lines[end:]


def section_text(plan: dict, framework: str, path: str | None) -> str | None:
    """Return the paas-config.yaml section from a file, or from the plan."""
    if path:
        return Path(path).read_text(encoding="utf-8")
    entry = (plan.get("frameworks") or {}).get(framework) or {}
    section = (entry.get("paas_config") if isinstance(entry, dict) else None) or plan.get(
        "paas_config"
    )
    if isinstance(section, dict):
        return yaml.safe_dump(section, sort_keys=False)
    return section or None


def validate_paas_config(repo: Path, text: str, requires: dict | None) -> str:
    """Validate paas-config.yaml with paas-charm's model, and return a note.

    The model checks each relation section against the interface of the declared endpoint, so
    it needs the charm's requires.
    """
    relation_interfaces = {
        name: (meta or {}).get("interface") for name, meta in (requires or {}).items()
    }
    python = repo / ".tox/unit/bin/python"
    if not python.exists():
        return "PaasConfig check skipped: .tox/unit doesn't exist"
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "paas-config.yaml").write_text(text, encoding="utf-8")
        result = subprocess.run(  # nosec B603
            [
                str(python),
                "-c",
                VALIDATOR,
                str(repo / "src"),
                tmp,
                json.dumps(relation_interfaces),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    message = (result.stdout + result.stderr).strip().splitlines()
    if result.returncode == 3:
        return f"PaasConfig check skipped: {message[-1] if message else 'import failed'}"
    if result.returncode != 0:
        raise EditError(f"paas-config.yaml fails PaasConfig: {message[-1] if message else '?'}")
    return "paas-config.yaml passes PaasConfig"


def diff(path: Path, old: str, new: str, repo: Path) -> str:
    """Return a unified diff of a file's change, marking a missing final newline like git."""
    name = str(path.relative_to(repo))
    lines = difflib.unified_diff(
        old.splitlines(keepends=True),
        new.splitlines(keepends=True),
        fromfile=f"a/{name}",
        tofile=f"b/{name}",
    )
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in lines
    )


@dataclass
class CharmEdit:
    """The planned edits of one example charm's charmcraft.yaml."""

    lines: list[str]
    expected: dict
    notes: list[str] = field(default_factory=list)


def declare_endpoint(edit: CharmEdit, args: argparse.Namespace) -> None:
    """Plan the endpoint under requires, unless it's declared already."""
    declared = (edit.expected.get("requires") or {}).get(args.relation)
    if isinstance(declared, dict):
        if declared.get("interface") != args.interface:
            raise EditError(
                f"requires.{args.relation} has interface {declared.get('interface')}, "
                f"not {args.interface}"
            )
        edit.notes.append(f"requires.{args.relation} is declared already")
        return
    edit.lines, where = add_requires(edit.lines, args.relation, args.interface, args.limit)
    entry: dict = {"interface": args.interface, "optional": True}
    if args.limit:
        entry["limit"] = 1
    edit.expected.setdefault("requires", {})[args.relation] = entry
    edit.notes.append(f"declared requires.{args.relation} {where}")


def declare_charm_lib(edit: CharmEdit, charm_lib: str) -> None:
    """Plan the charm library in charm-libs, unless it's there already."""
    lib, _, version = charm_lib.rpartition(":")
    if not lib or not version:
        raise EditError(f"--charm-lib needs <lib>:<version>, not {charm_lib}")
    new_lines, note, parsed = add_charm_lib(edit.lines, lib, version)
    if new_lines is not edit.lines:
        edit.expected.setdefault("charm-libs", []).append({"lib": lib, "version": parsed})
    edit.lines = new_lines
    edit.notes.append(note)


def insert_children(lines: list[str], key: str, children: dict) -> list[str]:
    """Return the lines with new keys added at the end of a top-level mapping block."""
    block = find_block(lines, key)
    if block is None:
        raise EditError(f"paas-config.yaml has no top-level {key} block")
    start, end = block
    indent, _ = child_keys(lines, start, end)
    dumped = yaml.safe_dump(children, sort_keys=False).rstrip("\n").split("\n")
    return lines[:end] + [f"{' ' * indent}{line}" for line in dumped] + lines[end:]


def append_section(
    edit: CharmEdit, repo: Path, old_config: str | None, section: str
) -> str | None:
    """Plan the paas-config.yaml section and its packing, and return the file's new text.

    A top-level key that the file has already, such as `relations`, is merged one level down:
    the missing children are added at the end of its block, and existing ones are left as they
    are.
    """
    section_data = yaml.safe_load(section)
    if not isinstance(section_data, dict) or not section_data:
        raise EditError("the paas-config.yaml section isn't a YAML mapping")
    current = yaml.safe_load(old_config or "") or {}
    expected = copy.deepcopy(current)
    appended: dict = {}
    nested: dict = {}
    differ: list[str] = []
    for key, value in section_data.items():
        if key not in current:
            appended[key] = value
            expected[key] = value
        elif isinstance(value, dict) and isinstance(current[key], dict):
            missing = {child: data for child, data in value.items() if child not in current[key]}
            differ += [
                f"{key}.{child}"
                for child, data in value.items()
                if child in current[key] and current[key][child] != data
            ]
            if missing:
                nested[key] = missing
                expected[key] = {**current[key], **missing}
        elif current[key] != value:
            differ.append(key)
    if differ:
        edit.notes.append(f"paas-config.yaml has other values for {', '.join(differ)}; left as is")
    new_config = old_config
    if appended or nested:
        if old_config is None:
            year = datetime.date.today().year
            new_config = (
                f"# Copyright {year} Canonical Ltd.\n# See LICENSE file for licensing details.\n\n"
            )
        else:
            new_config = old_config if old_config.endswith("\n") else old_config + "\n"
        lines = new_config.split("\n")
        for key, children in nested.items():
            lines = insert_children(lines, key, children)
        new_config = "\n".join(lines)
        if appended:
            new_config += yaml.safe_dump(appended, sort_keys=False)
        if yaml.safe_load(new_config) != expected:
            raise EditError("adding the section changed other settings")
        added = [
            *appended,
            *(f"{key}.{child}" for key, value in nested.items() for child in value),
        ]
        edit.notes.append(f"added {', '.join(added)} to paas-config.yaml")
        edit.notes.append(validate_paas_config(repo, new_config, edit.expected.get("requires")))
    elif not differ:
        edit.notes.append("paas-config.yaml has the section already")
    if not cp.packs_paas_config(edit.expected):
        edit.lines = add_config_part(edit.lines)
        edit.expected.setdefault("parts", {})["config"] = {
            "plugin": "dump",
            "source": ".",
            "stage": ["paas-config.yaml"],
        }
        edit.notes.append(
            "added the `config` part that packs paas-config.yaml. Settings already in the file "
            f"that this turns on: {', '.join(current) or 'none'}"
        )
    return new_config


def process(args: argparse.Namespace, repo: Path, plan: dict, framework: str) -> bool:
    """Edit one framework's example charm, and return whether it succeeded."""
    charm_dir = repo / "examples" / cp.FRAMEWORKS[framework].example / "charm"
    charmcraft_path = charm_dir / "charmcraft.yaml"
    config_path = charm_dir / "paas-config.yaml"
    print(f"{framework}: {charm_dir.relative_to(repo)}")
    try:
        old_charmcraft = charmcraft_path.read_text(encoding="utf-8")
        old_data = yaml.safe_load(old_charmcraft) or {}
        edit = CharmEdit(old_charmcraft.split("\n"), copy.deepcopy(old_data))
        declare_endpoint(edit, args)
        if args.charm_lib:
            declare_charm_lib(edit, args.charm_lib)
        old_config = config_path.read_text(encoding="utf-8") if config_path.exists() else None
        new_config = old_config
        if section := section_text(plan, framework, args.paas_config_file):
            new_config = append_section(edit, repo, old_config, section)
        new_charmcraft = "\n".join(edit.lines)
        if new_charmcraft != old_charmcraft and yaml.safe_load(new_charmcraft) != edit.expected:
            raise EditError("the edited charmcraft.yaml doesn't parse to the expected data")
    except (EditError, yaml.YAMLError, OSError) as exc:
        print(f"  error: {exc}. Nothing written for {framework}.")
        return False

    for note in edit.notes:
        print(f"  {note}")
    changes = [(charmcraft_path, old_charmcraft, new_charmcraft)]
    if new_config is not None:
        changes.append((config_path, old_config or "", new_config))
    changes = [change for change in changes if change[1] != change[2]]
    if not changes:
        print("  nothing to change")
    for path, old, new in changes:
        if args.dry_run:
            print(diff(path, old, new, repo), end="")
        else:
            path.write_text(new, encoding="utf-8")
            print(f"  wrote {path.relative_to(repo)}")
    return True


def main() -> int:
    """Parse the options and edit each framework's example charm."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--relation", required=True, help="Endpoint name, e.g. opensearch.")
    parser.add_argument("--interface", help="Interface (default: the plan's interface).")
    parser.add_argument(
        "--frameworks",
        nargs="*",
        default=[],
        help="Frameworks, comma or space separated (default: the plan's frameworks).",
    )
    parser.add_argument("--exclude", nargs="*", default=[], help="Frameworks to leave out.")
    limit = parser.add_mutually_exclusive_group()
    limit.add_argument("--limit", dest="limit", action="store_true", default=None)
    limit.add_argument(
        "--no-limit",
        dest="limit",
        action="store_false",
        help="Leave out `limit: 1` (default: the plan's limit; limit: 1 without a plan).",
    )
    parser.add_argument(
        "--charm-lib", help="Charm library as <lib>:<version> (default: the plan's charm_lib)."
    )
    parser.add_argument(
        "--paas-config-file",
        help="YAML file with the paas-config.yaml section (default: the plan's section).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print diffs; write nothing.")
    parser.add_argument("--repo", default=".", help="paas-charm checkout (default: .).")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if not (repo / "src/paas_charm/charm.py").exists() or not (repo / "examples").is_dir():
        sys.stderr.write(f"error: {repo} isn't a paas-charm checkout (no src/paas_charm).\n")
        return 2
    args.relation = args.relation.strip()
    plan = cp.load_plan(cp.plan_file(repo, args.relation))
    args.interface = args.interface or plan.get("interface")
    if not args.interface:
        sys.stderr.write("error: give --interface, or write the plan file first.\n")
        return 2
    if args.limit is None:
        args.limit = plan.get("limit", 1) is not None
    args.charm_lib = args.charm_lib or plan.get("charm_lib")
    planned = [str(key) for key in plan.get("frameworks") or []]
    targets = cp.normalize_frameworks(args.frameworks) or cp.normalize_frameworks(planned)
    if not targets:
        sys.stderr.write("error: give --frameworks, or write the plan file first.\n")
        return 2
    excluded = cp.normalize_frameworks(args.exclude)
    results = [process(args, repo, plan, key) for key in targets if key not in excluded]
    if args.dry_run:
        print("Dry run: nothing written.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
