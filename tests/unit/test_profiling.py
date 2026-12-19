# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for the py-spy report of the integration tests."""

import linecache
import pathlib

from tests.integration import profiling
from tests.integration.profiling import _label, report

_SITE_PACKAGES = "/venv/lib/python3.14/site-packages"
_INTEGRATION_TESTS = "/proj/tests/integration"
_JUJU = f"{_SITE_PACKAGES}/jubilant/_juju.py"
_TEST = f"{_INTEGRATION_TESTS}/integrations/test_loki.py"


def _speedscope_document() -> dict:
    """Return a speedscope document with a pytest thread and an idle thread.

    Each sample of the pytest thread weighs the number of seconds noted next to it.
    """

    def frame(name, file, line=1):
        """Return a frame as py-spy writes it to a speedscope document."""
        return {"name": name, "file": file, "line": line}

    frames = [
        frame("wrap_session", f"{_SITE_PACKAGES}/_pytest/main.py", 333),
        frame("test_loki", _TEST, 48),
        frame("loki_app_fixture", f"{_INTEGRATION_TESTS}/integrations/conftest.py", 739),
        frame("Juju.wait", _JUJU, 1748),  # the line that calls time.sleep
        # py-spy names a method after its class.
        frame("Juju.deploy", _JUJU),
        frame("Juju._cli", _JUJU),
        frame("run", "/usr/lib/python3.14/subprocess.py", 557),
        frame("sleep", f"{_SITE_PACKAGES}/tenacity/tenacity.py"),
        frame("_new_conn", f"{_SITE_PACKAGES}/urllib3/connection.py"),
        frame("wait", "/usr/lib/python3.14/threading.py"),
        frame("<module>", _JUJU),
        # Waiting for the output of a command ends in a selector loop.
        frame("_PollLikeSelector.select", "/usr/lib/python3.14/selectors.py", 398),
        frame("Retry.sleep", f"{_SITE_PACKAGES}/urllib3/util/retry.py"),
        frame("test_loki", _TEST, 52),  # another line that calls time.sleep
    ]

    def stack(*indices: int) -> list[int]:
        """Return a stack of the frames at the given positions."""
        return list(indices)

    samples = [
        (stack(0, 1, 3), 2.0),  # the test sleeps between status polls
        (stack(0, 1, 3, 5, 6, 11), 1.0),  # the test polls the status
        (stack(0, 2, 4, 5, 6, 11), 4.0),  # the fixture deploys an application
        (stack(0, 1, 7), 1.0),  # the test waits between tenacity retries
        (stack(0, 1, 12), 0.5),  # urllib3 waits before it sends a request again
        (stack(0, 1, 8), 1.0),  # the test waits for an HTTP response
        (stack(0, 13), 0.5),  # the test sleeps in its own code
        (stack(0, 10), 0.5),  # the session imports jubilant
        (stack(), 5.0),  # py-spy could not read the stack
    ]
    return {
        "shared": {"frames": frames},
        "profiles": [
            {
                "name": "Thread 1",
                "samples": [sample for sample, _ in samples],
                "weights": [weight for _, weight in samples],
            },
            {
                "name": "Thread 2",
                "samples": [[9]],
                "weights": [100.0],
            },
        ],
    }


def _row(text: str, label: str) -> list[str]:
    """Return the numbers of the first report line that starts with ``label``."""
    line = next(line for line in text.splitlines() if line.startswith(label))
    return line.split()[-7:]


def test_report(monkeypatch) -> None:
    """
    arrange: a profile of a pytest thread next to an idle thread with more time, and the source
        lines that the innermost frames of the stacks are at.
    act: report where the time went.
    assert: only the pytest thread is reported, by Juju call and by test code, and by what the
        thread waited for; code that only runs in the jubilant module is not a Juju call.
    """
    sleep_lines = {
        (_JUJU, 1748): "            time.sleep(delay)",
        (_TEST, 52): "        time.sleep(1)",
    }
    monkeypatch.setattr(
        linecache, "getline", lambda file, line, *_: sleep_lines.get((file, line), "")
    )

    text = report(_speedscope_document())

    assert text.startswith("py-spy: 10.5 s sampled on the pytest thread")
    assert _row(text, "Juju.wait") == ["3.0", "28.6%", "2.0", "1.0", "0.0", "0.0", "0.0"]
    assert _row(text, "Juju.deploy") == ["4.0", "38.1%", "0.0", "4.0", "0.0", "0.0", "0.0"]
    assert _row(text, "not in a Juju call") == ["3.5", "33.3%", "0.5", "0.0", "1.5", "1.0", "0.5"]
    label = "integrations/test_loki.py:test_loki"
    assert _row(text, label) == ["6.0", "57.1%", "2.5", "1.0", "1.5", "1.0", "0.0"]
    label = "integrations/conftest.py:loki_app_fixture"
    assert _row(text, label) == ["4.0", "38.1%", "0.0", "4.0", "0.0", "0.0", "0.0"]
    label = "outside tests and fixtures"
    assert _row(text, label) == ["0.5", "4.8%", "0.0", "0.0", "0.0", "0.0", "0.5"]


def test_waited_for_without_source(monkeypatch) -> None:
    """
    arrange: a stack whose innermost frame is at a sleep, with no source file to read.
    act: find what the stack waits for.
    assert: the stack counts as other time, because the call to time.sleep cannot be seen.
    """
    monkeypatch.setattr(linecache, "getline", lambda file, line, *_: "")
    stack = [{"name": "test_a", "file": "/elsewhere/test_a.py", "line": 5}]

    assert profiling._waited_for(stack) == "other"


def test_label() -> None:
    """
    arrange: test files below and outside ``tests/integration``, and a long function name.
    act: label a function of each file.
    assert: files below ``tests/integration`` are named relative to it, others by their folder,
        and a long label is cut in its file name and not in the function name.
    """
    folder = pathlib.PurePosixPath(f"{_INTEGRATION_TESTS}/integrations")
    assert _label(folder / "conftest.py", "ingress_provider_fixture") == (
        "integrations/conftest.py:ingress_provider_fixture"
    )
    assert _label(pathlib.PurePosixPath("/elsewhere/tests/unit/test_a.py"), "test_a") == (
        "unit/test_a.py:test_a"
    )

    function = "test_" + "x" * 20
    label = _label(folder / "test_a_long_file_name.py", function)

    assert label == "integrations/test_a_long_file_name:" + function
    assert len(label) == 60
