# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

import jubilant
import pytest
import requests

from tests.integration.integrations.conftest import (
    HOSTNAME,
    gateway_lb_ip,
    ingress_relation,
    pin_dns,
)
from tests.integration.types import App


@pytest.mark.parametrize(
    "app_fixture, endpoint, expected_text",
    [
        ("django_app", "/len/users", None),
        ("expressjs_app", "/", None),
        ("fastapi_app", "/", '"Hello, World!"'),
        ("flask_app", "/", None),
        ("go_app", "/", "Hello, World!"),
        ("spring_boot_app", "/hello-world", None),
    ],
)
def test_ingress(
    juju: jubilant.Juju,
    app_fixture: App,
    endpoint: str,
    expected_text: str | None,
    request: pytest.FixtureRequest,
    ingress_provider: tuple[str, str],
    session_with_retry: requests.Session,
):
    app = request.getfixturevalue(app_fixture)
    # The shared session_with_retry fixture only mounts the retry adapter on
    # http://; reuse that same adapter for https:// without touching the fixture.
    session_with_retry.mount("https://", session_with_retry.get_adapter("http://"))
    with ingress_relation(juju, app, ingress_provider):
        lb_ip = gateway_lb_ip(juju, ingress_provider)
        with pin_dns(HOSTNAME, lb_ip):
            response = session_with_retry.get(
                f"https://{HOSTNAME}{endpoint}",
                verify=False,
                timeout=30,
            )
        assert response.status_code == 200
        if expected_text:
            assert response.text.strip() == expected_text


def test_multiple_ingress_relations_different_hostname(
    juju: jubilant.Juju,
    flask_app: App,
    ingress_provider: tuple[str, str],
    session_with_retry: requests.Session,
):
    """Verify a charm with multiple ingress relations exposes different ports simultaneously."""
    gateway_app, _ = ingress_provider
    metrics_configurator = "metrics-configurator"
    metrics_hostname = "metrics.test.local"
    session_with_retry.mount("https://", session_with_retry.get_adapter("http://"))

    juju.deploy(
        charm="ingress-configurator",
        app=metrics_configurator,
        channel="latest/stable",
        trust=True,
        config={"hostname": metrics_hostname},
    )
    juju.integrate(f"{metrics_configurator}:gateway-route", f"{gateway_app}:gateway-route")
    try:
        with (
            ingress_relation(juju, flask_app, ingress_provider, relation_name="ingress"),
            ingress_relation(
                juju,
                flask_app,
                (gateway_app, metrics_configurator),
                relation_name="metrics-ingress",
            ),
        ):
            lb_ip = gateway_lb_ip(juju, ingress_provider)
            with pin_dns(HOSTNAME, lb_ip):
                app_response = session_with_retry.get(
                    f"https://{HOSTNAME}/",
                    verify=False,
                    timeout=30,
                )
            assert app_response.status_code == 200

            with pin_dns(metrics_hostname, lb_ip):
                metrics_response = session_with_retry.get(
                    f"https://{metrics_hostname}/metrics",
                    verify=False,
                    timeout=30,
                )
            assert metrics_response.status_code == 200
            assert "# HELP" in metrics_response.text
    finally:
        juju.remove_application(metrics_configurator, destroy_storage=True)
        juju.wait(
            lambda status: metrics_configurator not in status.apps,
            timeout=5 * 60,
            delay=5,
        )


def test_multiple_ingress_relations_same_hostname(
    juju: jubilant.Juju,
    flask_app: App,
    ingress_provider: tuple[str, str],
    session_with_retry: requests.Session,
):
    """Verify two ingress relations on one hostname route by path to different ports.

    The provider strips the matched prefix, so /stats/metrics reaches the exporter as /metrics.
    """
    gateway_app, _ = ingress_provider
    metrics_configurator = "metrics-configurator"
    session_with_retry.mount("https://", session_with_retry.get_adapter("http://"))

    juju.deploy(
        charm="ingress-configurator",
        app=metrics_configurator,
        channel="latest/stable",
        trust=True,
        config={"hostname": HOSTNAME, "paths": "/stats"},
    )
    juju.integrate(f"{metrics_configurator}:gateway-route", f"{gateway_app}:gateway-route")
    try:
        with (
            ingress_relation(juju, flask_app, ingress_provider, relation_name="ingress"),
            ingress_relation(
                juju,
                flask_app,
                (gateway_app, metrics_configurator),
                relation_name="metrics-ingress",
            ),
        ):
            lb_ip = gateway_lb_ip(juju, ingress_provider)
            with pin_dns(HOSTNAME, lb_ip):
                app_response = session_with_retry.get(
                    f"https://{HOSTNAME}/",
                    verify=False,
                    timeout=30,
                )
                metrics_response = session_with_retry.get(
                    f"https://{HOSTNAME}/stats/metrics",
                    verify=False,
                    timeout=30,
                )
            assert app_response.status_code == 200
            assert metrics_response.status_code == 200
            assert "# HELP" in metrics_response.text
    finally:
        juju.remove_application(metrics_configurator, destroy_storage=True)
        juju.wait(
            lambda status: metrics_configurator not in status.apps,
            timeout=5 * 60,
            delay=5,
        )
