#!/usr/bin/env python3
# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Integration tests for 12Factor charms Loki integration."""

import logging
import time

import jubilant
import pytest
import requests

from tests.integration.helpers import wait_for_workload
from tests.integration.types import App

logger = logging.getLogger(__name__)


@pytest.mark.parametrize(
    "app_fixture, port",
    [
        pytest.param("flask_app", 8000, id="flask"),
        pytest.param("django_app", 8000, id="django"),
        pytest.param("spring_boot_app", 8080, id="spring-boot"),
        pytest.param("expressjs_app", 8080, id="expressjs"),
        pytest.param("go_app", 8080, id="go"),
        pytest.param("fastapi_app", 8000, id="fastapi"),
    ],
)
def test_loki_integration(
    juju: jubilant.Juju,
    app_fixture: str,
    port: int,
    loki_app: App,
    session_with_retry: requests.Session,
    request: pytest.FixtureRequest,
):
    """
    arrange: after the charm has been deployed.
    act: establish relations established with loki charm.
    assert: loki joins relation successfully, logs are being output to container and to files for
        loki to scrape.
    """
    app = request.getfixturevalue(app_fixture)
    try:
        juju.integrate(loki_app.name, app.name)
        juju.wait(lambda status: jubilant.all_active(status, app.name, loki_app.name), delay=10)
        status = juju.status()
        unit_ip = status.apps[app.name].units[app.name + "/0"].address
        # A relation change restarts the workload, so it can be briefly unreachable here.
        wait_for_workload(f"http://{unit_ip}:{port}", session=session_with_retry, timeout=10)
        # populate the access log; the session retries while the workload restarts
        for _ in range(10):
            session_with_retry.get(f"http://{unit_ip}:{port}", timeout=10)
        # Give some time for the logs to be pushed to loki.
        time.sleep(10)
        loki_ip = status.apps[loki_app.name].units[loki_app.name + "/0"].address
        log_query = session_with_retry.get(
            f"http://{loki_ip}:3100/loki/api/v1/query_range",
            timeout=10,
            params={"query": f'{{juju_application="{app.name}"}}'},
        ).json()
        # In Flask and Django, other streams exists (like the celery workers).
        # Just test that there is something.
        result = log_query["data"]["result"]
        assert result
        log = result[-1]
        logging.info("retrieve sample application log: %s", log)
        assert log["values"]
        assert "filename" not in log["stream"]
    finally:
        juju.remove_relation(loki_app.name, app.name)
