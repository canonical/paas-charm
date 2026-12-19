# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

import contextlib
from collections.abc import Iterator
from secrets import token_hex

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

ADMIN_HOSTNAME = "admin.test.local"
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "integration-test-password"


def _wait_for_flask(juju: jubilant.Juju, app_name: str) -> None:
    """Wait for Flask to finish reconciling and become active."""
    juju.wait(
        lambda status: jubilant.all_active(status, app_name)
        and jubilant.all_agents_idle(status, app_name),
        timeout=10 * 60,
        delay=5,
    )


@pytest.fixture(name="admin_password")
def configured_admin_password(juju: jubilant.Juju, flask_app: App) -> Iterator[str]:
    """Configure a dedicated admin password and restore the previous configuration."""
    original_config = juju.config(flask_app.name).get("admin-password")
    secret_id = juju.add_secret(
        f"flask-admin-{token_hex(4)}",
        {"password": ADMIN_PASSWORD},
    )
    try:
        juju.grant_secret(secret_id, flask_app.name)
        juju.config(flask_app.name, {"admin-password": secret_id})
        _wait_for_flask(juju, flask_app.name)
        yield ADMIN_PASSWORD
    finally:
        try:
            if original_config:
                juju.config(flask_app.name, {"admin-password": str(original_config)})
            else:
                juju.config(flask_app.name, reset=["admin-password"])
            _wait_for_flask(juju, flask_app.name)
        finally:
            juju.remove_secret(secret_id)


@contextlib.contextmanager
def admin_ingress(
    juju: jubilant.Juju,
    flask_app: App,
    ingress_provider: tuple[str, str],
    hostname: str,
    paths: str | None = None,
) -> Iterator[str]:
    """Expose the user and admin applications through separate ingress relations.

    Yields:
        The gateway load-balancer IP address.
    """
    gateway_app, _ = ingress_provider
    configurator = f"admin-configurator-{token_hex(3)}"
    config = {"hostname": hostname}
    if paths is not None:
        config["paths"] = paths

    juju.deploy(
        charm="ingress-configurator",
        app=configurator,
        channel="latest/stable",
        trust=True,
        config=config,
    )
    try:
        juju.integrate(f"{configurator}:gateway-route", f"{gateway_app}:gateway-route")
        with (
            ingress_relation(juju, flask_app, ingress_provider, relation_name="ingress"),
            ingress_relation(
                juju,
                flask_app,
                (gateway_app, configurator),
                relation_name="admin-ingress",
            ),
        ):
            yield gateway_lb_ip(juju, ingress_provider)
    finally:
        juju.remove_application(configurator, destroy_storage=True)
        juju.wait(
            lambda status: configurator not in status.apps,
            timeout=5 * 60,
            delay=5,
        )


def _assert_user_ingress(session: requests.Session, admin_password: str) -> None:
    """Check that normal ingress exposes only the user application and no admin password."""
    response = session.get(f"https://{HOSTNAME}/", verify=False, timeout=30)
    assert response.status_code == 200
    assert response.text.strip() == "Hello, World!"

    # The shared session retries 404 responses, so use a direct request for this negative check.
    admin_response = requests.get(f"https://{HOSTNAME}/admin", verify=False, timeout=30)
    assert admin_response.status_code == 404

    environment_response = session.get(f"https://{HOSTNAME}/env", verify=False, timeout=30)
    assert environment_response.status_code == 200
    assert "ADMIN_PASSWORD" not in environment_response.json()
    assert admin_password not in environment_response.text


def _assert_admin_ingress(session: requests.Session, url: str, password: str) -> None:
    """Check that admin ingress requires valid credentials before returning the admin view."""
    unauthenticated = session.get(url, verify=False, timeout=30)
    assert unauthenticated.status_code == 401
    assert unauthenticated.headers["WWW-Authenticate"].startswith("Basic")

    wrong_password = session.get(
        url,
        auth=(ADMIN_USERNAME, "wrong-password"),
        verify=False,
        timeout=30,
    )
    assert wrong_password.status_code == 401

    authenticated = session.get(
        url,
        auth=(ADMIN_USERNAME, password),
        verify=False,
        timeout=30,
    )
    assert authenticated.status_code == 200
    assert authenticated.text.strip() == "Admin view"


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
    admin_password: str,
):
    """Verify separate hostnames expose the user and admin applications on different ports."""
    session_with_retry.mount("https://", session_with_retry.get_adapter("http://"))

    with admin_ingress(juju, flask_app, ingress_provider, ADMIN_HOSTNAME) as lb_ip:
        with pin_dns(HOSTNAME, lb_ip):
            _assert_user_ingress(session_with_retry, admin_password)
        with pin_dns(ADMIN_HOSTNAME, lb_ip):
            _assert_admin_ingress(
                session_with_retry,
                f"https://{ADMIN_HOSTNAME}/",
                admin_password,
            )


def test_multiple_ingress_relations_same_hostname(
    juju: jubilant.Juju,
    flask_app: App,
    ingress_provider: tuple[str, str],
    session_with_retry: requests.Session,
    admin_password: str,
):
    """Verify path routing exposes the admin application and strips its matched prefix."""
    session_with_retry.mount("https://", session_with_retry.get_adapter("http://"))

    with admin_ingress(
        juju,
        flask_app,
        ingress_provider,
        HOSTNAME,
        paths="/management",
    ) as lb_ip:
        with pin_dns(HOSTNAME, lb_ip):
            _assert_user_ingress(session_with_retry, admin_password)
            _assert_admin_ingress(
                session_with_retry,
                f"https://{HOSTNAME}/management/",
                admin_password,
            )
