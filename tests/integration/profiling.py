# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Profile the integration tests with py-spy and report where their time went.

``tox -e integration-profile`` runs this script in place of pytest. The script starts pytest
under ``py-spy record --idle``, so time spent sleeping or waiting for a ``juju`` command is
sampled as well. When the run ends, it prints two tables:

* time by Juju call, for example ``Juju.wait`` or ``Juju.deploy``
* time by test function or fixture

The columns of both tables show what the pytest thread was waiting for. The speedscope profile
written next to them can be opened in a flame graph viewer such as https://www.speedscope.app.
"""

import argparse
import json
import linecache
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable

import pytest

# What a sampled stack is waiting for, in the order the columns are shown.
_COLUMNS = ("sleep", "subprocess", "retry", "HTTP", "other")
_NO_JUJU_CALL = "not in a Juju call"
_NO_TEST_CODE = "outside tests and fixtures"
_MAX_LABEL_LENGTH = 60
_JUJU_CALL_ROWS = 10
_TEST_CODE_ROWS = 15

_Frame = dict[str, Any]
_Stack = list[_Frame]
_Stacks = list[tuple[_Stack, float]]
_Table = dict[str, dict[str, float]]
_SLEEP_CALL = re.compile(r"\btime\.sleep\(")


def _waited_for(stack: _Stack) -> str:
    """Return what a sampled stack is waiting for.

    Code that blocks in a builtin call such as ``time.sleep``, or in a read from a pipe, has no
    Python frame of its own, so the last frames on the stack stand in for it:

    * a frame of ``subprocess`` means that the thread waits for a command to finish,
    * a frame of tenacity or of the retry code of urllib3 means that the thread waits between
      two attempts of a request,
    * another frame of ``urllib3`` or ``requests`` means that the thread waits for an HTTP
      response,
    * a frame whose current line calls ``time.sleep`` means that the thread sleeps, which covers
      the pause between the status polls of ``Juju.wait`` as well as a sleep in a test.

    Args:
        stack: A sampled stack, ordered from the outermost to the innermost frame.

    Returns:
        The name of the column that the stack counts under.
    """
    for frame in reversed(stack):
        file = frame["file"]
        if file.endswith("/subprocess.py"):
            return "subprocess"
        if "/tenacity/" in file or file.endswith("/urllib3/util/retry.py"):
            return "retry"
        if "/urllib3/" in file or "/requests/" in file:
            return "HTTP"
    innermost = stack[-1]
    line = linecache.getline(innermost["file"], innermost["line"] or 0)
    return "sleep" if _SLEEP_CALL.search(line) else "other"


def _juju_call(stack: _Stack) -> str:
    """Return the outermost Juju call of a stack.

    Code that runs in the jubilant module outside its methods, such as an import of it, is not
    a Juju call.

    Args:
        stack: A sampled stack, ordered from the outermost to the innermost frame.

    Returns:
        A label such as ``Juju.wait``, or a label stating that the stack has no Juju call.
    """
    for frame in stack:
        # py-spy names a method after its class, for example ``Juju.wait``.
        if not frame["name"].startswith("<") and frame["file"].endswith("jubilant/_juju.py"):
            return frame["name"]
    return _NO_JUJU_CALL


def _test_code(stack: _Stack) -> str:
    """Return the outermost test function or fixture of a stack.

    Args:
        stack: A sampled stack, ordered from the outermost to the innermost frame.

    Returns:
        A label such as ``integrations/test_loki.py:test_loki``, or a label stating that the
        stack runs outside the tests and their fixtures.
    """
    for frame in stack:
        path = pathlib.PurePosixPath(frame["file"])
        is_test = path.name.startswith("test_") and path.suffix == ".py"
        if path.name == "conftest.py" or is_test:
            return _label(path, frame["name"])
    return _NO_TEST_CODE


def _label(path: pathlib.PurePosixPath, function: str) -> str:
    """Return a label for a function of a test file that fits on a line.

    Files below ``tests/integration`` are named relative to it. A label that is too long is cut in
    its file name, so that the function name stays readable.

    Args:
        path: The file that defines the function.
        function: The name of the function.

    Returns:
        The label, in the form ``file:function``.
    """
    relative = str(path).partition("/tests/integration/")[2]
    location = relative or f"{path.parent.name}/{path.name}"
    limit = max(_MAX_LABEL_LENGTH - len(function) - 1, 1)
    return f"{location[:limit]}:{function}"


def _pytest_thread_stacks(document: dict[str, Any]) -> _Stacks:
    """Return the stacks sampled on the thread that runs pytest, with their weights in seconds.

    py-spy writes one profile per thread. Idle threads are sampled as well, so only the thread
    that runs pytest is reported: the one with the most time in pytest's own code.

    Args:
        document: A speedscope document written by ``py-spy record --format speedscope``.

    Returns:
        The stacks of the pytest thread. Stacks that py-spy could not read are left out.
    """
    frames = document["shared"]["frames"]

    def time_in_pytest(profile: dict[str, Any]) -> float:
        """Return the time of a thread spent in stacks with a frame from pytest."""
        total = 0.0
        for stack, weight in zip(profile["samples"], profile["weights"], strict=True):
            if any("/_pytest/" in frames[index]["file"] for index in stack):
                total += weight
        return total

    profiles = document["profiles"]
    thread = max(range(len(profiles)), key=lambda index: time_in_pytest(profiles[index]))
    profile = profiles[thread]
    return [
        ([frames[index] for index in stack], weight)
        for stack, weight in zip(profile["samples"], profile["weights"], strict=True)
        if stack
    ]


def _time_by(stacks: _Stacks, row_of: Callable[[_Stack], str]) -> _Table:
    """Spread the sampled time over rows and over the columns of ``_COLUMNS``.

    Args:
        stacks: The sampled stacks with their weights in seconds.
        row_of: Function that returns the row of a stack.

    Returns:
        For each row, the time in seconds counted under each column.
    """
    table: _Table = {}
    for stack, weight in stacks:
        row = table.setdefault(row_of(stack), {})
        column = _waited_for(stack)
        row[column] = row.get(column, 0.0) + weight
    return table


def _format_table(title: str, table: _Table, total: float, rows: int) -> list[str]:
    """Return the lines of a table with the rows that have the most time first.

    Args:
        title: First line of the table.
        table: Time per row and column, in seconds.
        total: Sampled time that the shares are relative to, in seconds.
        rows: Number of rows to show.

    Returns:
        The lines to print.
    """
    width = max((len(row) for row in table), default=1)
    header = f"{'':<{width}}    total  share" + "".join(f"{column:>11}" for column in _COLUMNS)
    lines = [title, header]
    by_time = sorted(table.items(), key=lambda item: -sum(item[1].values()))
    for row, columns in by_time[:rows]:
        row_total = sum(columns.values())
        cells = "".join(f"{columns.get(column, 0.0):>11.1f}" for column in _COLUMNS)
        share = f"{row_total / total:.1%}" if total else "-"
        lines.append(f"{row:<{width}} {row_total:>8.1f}  {share:>5}  {cells}")
    return lines


def report(document: dict[str, Any]) -> str:
    """Return a report of where the time of a profiled test run went.

    Args:
        document: A speedscope document written by ``py-spy record --format speedscope``.

    Returns:
        The report as plain text.
    """
    stacks = _pytest_thread_stacks(document)
    total = sum(weight for _, weight in stacks)
    juju_calls = _time_by(stacks, _juju_call)
    test_code = _time_by(stacks, _test_code)
    lines = [
        f"py-spy: {total:.1f} s sampled on the pytest thread, waiting time included",
        "Columns show what the thread was waiting for. sleep is time in time.sleep, for example "
        "between the status polls of Juju.wait; retry is the time between two attempts of a "
        "request; other is time spent in running code and in any other wait.",
    ]
    tables = (
        ("Time by Juju call, in seconds:", juju_calls, _JUJU_CALL_ROWS),
        ("Time by test function or fixture, in seconds:", test_code, _TEST_CODE_ROWS),
    )
    for title, table, rows in tables:
        lines += ["", *(_format_table(title, table, total, rows))]
    return "\n".join(lines)


def _run_pytest(status_file: pathlib.Path, pytest_args: list[str]) -> int:
    """Run pytest and record its exit status, which py-spy does not pass on.

    Args:
        status_file: File to write the exit status of pytest to.
        pytest_args: Command line arguments for pytest.

    Returns:
        The exit status of pytest.
    """
    status = int(pytest.main(pytest_args))
    status_file.write_text(str(status))
    return status


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Return the parsed command line of the script.

    Everything after a ``--`` separator is left to pytest, because pytest options such as
    ``-q`` would otherwise be rejected as unknown options of this script.

    Args:
        argv: Command line to parse; ``sys.argv`` is used if not given.

    Returns:
        The parsed command line, with the pytest arguments in ``pytest_args``.
    """
    argv = sys.argv[1:] if argv is None else list(argv)
    separator = argv.index("--") if "--" in argv else len(argv)
    script_args, rest = argv[:separator], argv[separator:]
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument(
        "--output",
        type=pathlib.Path,
        default=pathlib.Path("build") / "profile.speedscope.json",
        help="speedscope file to write (default: %(default)s)",
    )
    parser.add_argument(
        "--status-file",
        type=pathlib.Path,
        help="run pytest, write its exit status to this file and exit with it",
    )
    args = parser.parse_args(script_args)
    # The separator itself is not an argument of pytest.
    args.pytest_args = rest[1:]
    return args


def _record(py_spy: str, output: pathlib.Path, pytest_args: list[str]) -> int | None:
    """Run pytest under py-spy and return the exit status that pytest reported.

    This module runs again inside the profiled process to write the exit status to a file,
    because py-spy does not pass the exit status of the process it profiles on.

    Args:
        py_spy: Path to the py-spy executable.
        output: speedscope file for py-spy to write.
        pytest_args: Command line arguments for pytest.

    Returns:
        The exit status of pytest, or None when pytest did not report one.
    """
    with tempfile.TemporaryDirectory() as tmp:
        status_file = pathlib.Path(tmp) / "pytest-status"
        subprocess.run(
            [
                py_spy,
                "record",
                "--idle",
                "--format",
                "speedscope",
                "--output",
                str(output),
                "--",
                sys.executable,
                "-m",
                "tests.integration.profiling",
                "--status-file",
                str(status_file),
                "--",
                *pytest_args,
            ],
            check=False,
            env=_environment(),
        )
        if not status_file.exists():
            return None
        return int(status_file.read_text())


def _environment() -> dict[str, str]:
    """Return the environment for the profiled process, which must import this module.

    The module is started by name rather than by file name: running a script puts its folder on
    the import path, and ``tests/integration`` holds a ``types.py`` that would then shadow the
    standard library module of that name.

    Returns:
        The current environment, with the project root on ``PYTHONPATH``.
    """
    root = pathlib.Path(__file__).resolve().parents[2]
    python_path = [str(root), os.environ.get("PYTHONPATH", "")]
    return {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(path for path in python_path if path),
    }


def main(argv: list[str] | None = None) -> int:
    """Run pytest under py-spy, print the report and return the exit status of pytest.

    Args:
        argv: Command line to parse; ``sys.argv`` is used if not given.

    Returns:
        The exit status of pytest, or a failure when pytest could not be profiled.
    """
    args = _parse_args(argv)
    if args.status_file:
        return _run_pytest(args.status_file, args.pytest_args)

    py_spy = shutil.which("py-spy") or str(pathlib.Path(sys.executable).parent / "py-spy")
    if not pathlib.Path(py_spy).is_file():
        print(
            "py-spy is not installed; run this from the integration-profile tox environment",
            file=sys.stderr,
        )
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    status = _record(py_spy, args.output, args.pytest_args)

    if status is None:
        print(
            "pytest did not report an exit status; check the py-spy output above", file=sys.stderr
        )
        return 1
    # A problem with the report must not change the result of the tests.
    try:
        print(f"py-spy profile written to {args.output}; open it in https://www.speedscope.app")
        print(report(json.loads(args.output.read_text())))
    except (OSError, ValueError, KeyError, IndexError) as error:
        print(f"could not report the py-spy profile: {error!r}", file=sys.stderr)
    return status


if __name__ == "__main__":
    sys.exit(main())
