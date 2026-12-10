# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for the py-spy report of the integration tests."""

import pathlib

from tests.integration.profiling import _label, report

_SITE_PACKAGES = "/venv/lib/python3.14/site-packages"
_INTEGRATION_TESTS = "/proj/tests/integration"


def _speedscope_document() -> dict:
    """Return a speedscope document with a pytest thread and an idle thread.

    Each sample of the pytest thread weighs one second, except where noted.
    """
    pytest_main = {"name": "wrap_session", "file": f"{_SITE_PACKAGES}/_pytest/main.py"}
    test = {"name": "test_loki", "file": f"{_INTEGRATION_TESTS}/integrations/test_loki.py"}
    fixture = {
        "name": "loki_app_fixture",
        "file": f"{_INTEGRATION_TESTS}/integrations/conftest.py",
    }
    # py-spy names a method after its class.
    juju_wait = {"name": "Juju.wait", "file": f"{_SITE_PACKAGES}/jubilant/_juju.py"}
    juju_deploy = {"name": "Juju.deploy", "file": f"{_SITE_PACKAGES}/jubilant/_juju.py"}
    juju_cli = {"name": "Juju._cli", "file": f"{_SITE_PACKAGES}/jubilant/_juju.py"}
    subprocess = {"name": "run", "file": "/usr/lib/python3.14/subprocess.py"}
    tenacity = {"name": "sleep", "file": f"{_SITE_PACKAGES}/tenacity/tenacity.py"}
    urllib3 = {"name": "_new_conn", "file": f"{_SITE_PACKAGES}/urllib3/connection.py"}
    idle_thread = {"name": "wait", "file": "/usr/lib/python3.14/threading.py"}
    juju_import = {"name": "<module>", "file": f"{_SITE_PACKAGES}/jubilant/_juju.py"}
    frames = [
        pytest_main,
        test,
        fixture,
        juju_wait,
        juju_deploy,
        juju_cli,
        subprocess,
        tenacity,
        urllib3,
        idle_thread,
        juju_import,
    ]

    def stack(*indices: int) -> list[int]:
        """Return a stack of the frames at the given positions."""
        return list(indices)

    samples = [
        (stack(0, 1, 3), 2.0),  # the test sleeps between status polls
        (stack(0, 1, 3, 5, 6), 1.0),  # the test polls the status
        (stack(0, 2, 4, 5, 6), 4.0),  # the fixture deploys an application
        (stack(0, 1, 7), 1.0),  # the test waits between retries
        (stack(0, 1, 8), 1.0),  # the test waits for an HTTP response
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


def test_report() -> None:
    """
    arrange: a profile of a pytest thread next to an idle thread with more time.
    act: report where the time went.
    assert: only the pytest thread is reported, by Juju call and by test code, and by what the
        thread waited for; code that only runs in the jubilant module is not a Juju call.
    """
    text = report(_speedscope_document())

    assert text.startswith("py-spy: 9.5 s sampled on the pytest thread")
    assert _row(text, "Juju.wait") == ["3.0", "31.6%", "2.0", "1.0", "0.0", "0.0", "0.0"]
    assert _row(text, "Juju.deploy") == ["4.0", "42.1%", "0.0", "4.0", "0.0", "0.0", "0.0"]
    assert _row(text, "not in a Juju call") == ["2.5", "26.3%", "0.0", "0.0", "1.0", "1.0", "0.5"]
    label = "integrations/test_loki.py:test_loki"
    assert _row(text, label) == ["5.0", "52.6%", "2.0", "1.0", "1.0", "1.0", "0.0"]
    label = "integrations/conftest.py:loki_app_fixture"
    assert _row(text, label) == ["4.0", "42.1%", "0.0", "4.0", "0.0", "0.0", "0.0"]
    label = "outside tests and fixtures"
    assert _row(text, label) == ["0.5", "5.3%", "0.0", "0.0", "0.0", "0.0", "0.5"]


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
