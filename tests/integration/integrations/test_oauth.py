# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Integration tests for Oauth Integration."""

import json
import logging
import re

import jubilant
import pytest
import requests
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect, sync_playwright

from tests.integration.helpers import relation_exists
from tests.integration.types import App

logger = logging.getLogger(__name__)


@pytest.mark.parametrize(
    "app_fixture, endpoint",
    [
        ("flask_app", "login"),
        ("django_app", "auth_login"),
        ("expressjs_app", "login"),
        ("go_app", "login/openid-connect"),
        ("fastapi_app", "login"),
        ("spring_boot_app", "oauth2/authorization/oidc"),
    ],
)
def test_oauth_integrations(
    juju: jubilant.Juju,
    app_fixture: App,
    endpoint,
    request: pytest.FixtureRequest,
    identity_bundle,
    browser_context_manager,
    session_with_retry: requests.Session,
):
    """
    arrange: set up the test Juju model and deploy the workload charm.
    act: integrate with ingress and hydra.
    assert: the workload charm uses the Kratos charm as the idp.
    """
    test_email = "test@example.com"
    test_password = "Testing1"
    test_username = "admin"
    test_secret = "secret_password"

    app = request.getfixturevalue(app_fixture)
    status = juju.status()

    if not relation_exists(status, app.name, "ingress", "traefik-public"):
        juju.integrate(f"{app.name}:ingress", "traefik-public")

    juju.wait(
        lambda status: relation_exists(status, app.name, "ingress", "traefik-public")
        and jubilant.all_active(status, app.name, "traefik-public"),
        timeout=10 * 60,
        delay=5,
    )

    status = juju.status()
    if not relation_exists(status, app.name, "oidc", "hydra"):
        juju.integrate(f"{app.name}", "hydra")

    juju.wait(
        lambda status: relation_exists(status, app.name, "oidc", "hydra")
        and jubilant.all_active(status, app.name, "hydra"),
        timeout=10 * 60,
        delay=5,
    )

    if not _admin_identity_exists(juju, test_email):
        juju.run(
            "kratos/0",
            "create-admin-account",
            {"email": test_email, "username": test_username},
        )

    try:
        secret_id = juju.add_secret(test_secret, {"password": test_password})
    except jubilant.CLIError as e:
        if e.stderr != f'ERROR secret with name "{test_secret}" already exists\n':
            raise e
        secrets = json.loads(juju.cli("secrets", "--format", "json"))
        secret_id = [secret for secret in secrets if secrets[secret].get("name") == test_secret][0]

    juju.cli("grant-secret", secret_id, "kratos")
    result = juju.run(
        "kratos/0",
        "reset-password",
        {"email": test_email, "password-secret-id": secret_id.split(":")[-1]},
    )
    logger.info("results reset-password %s", result.results)

    res = json.loads(
        juju.run("traefik-public/0", "show-proxied-endpoints").results["proxied-endpoints"]
    )
    logger.info("result show-proxied %s", res)

    # make sure the app is alive
    response = session_with_retry.get(res[app.name]["url"], timeout=5, verify=False)
    assert response.status_code == 200

    _assert_idp_login_success(
        res[app.name]["url"], endpoint, test_email, test_username, test_password
    )


def _admin_identity_exists(juju, test_email):
    try:
        res = juju.run("kratos/0", "get-identity", {"email": test_email})
        return res.status == "completed"
    except jubilant.TaskError as e:
        logger.info(f"Error checking admin identity: {e}")
        return False


def _assert_idp_login_success(
    app_url: str,
    endpoint: str,
    test_email: str,
    test_username: str,
    test_password: str,
):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()
        try:
            login_identifiers = (test_email, test_username)
            login_succeeded = False
            max_flow_attempts = 3
            for flow_attempt in range(1, max_flow_attempts + 1):
                # Start a fresh Kratos login flow on every attempt: a stale flow id
                # (e.g. from a slow CI environment) can otherwise be rejected by
                # Kratos with a misleading "invalid password" error.
                page.goto(f"{app_url}/{endpoint}")
                logger.info("Page content: %s", page.content())
                expect(page).not_to_have_title(re.compile("Sign in failed"))
                for identifier in login_identifiers:
                    page.locator("input[name='identifier']").fill(identifier)
                    page.locator("input[type='password']").first.fill(test_password)
                    page.get_by_role("button", name="Sign in").click()
                    try:
                        page.wait_for_url(
                            re.compile(f"^{re.escape(app_url)}/profile.*"), timeout=15000
                        )
                        login_succeeded = True
                        break
                    except PlaywrightTimeoutError:
                        logger.warning(
                            "Login attempt failed with identifier %r"
                            " (flow attempt %d/%d); current url=%s",
                            identifier,
                            flow_attempt,
                            max_flow_attempts,
                            page.url,
                        )
                        if "Invalid identifier" not in page.content():
                            break
                if login_succeeded:
                    break

            if not login_succeeded:
                logger.error("Page content at error: %s", page.content())
                raise AssertionError(
                    f"OIDC login did not reach profile page, final url={page.url}"
                )

            expect(page).to_have_url(re.compile(f"^{re.escape(app_url)}/profile.*"))
            assert f"Welcome, {test_email}!" in page.content()
        finally:
            logger.info("Final page url %s", page.url)
            logger.info("Final Page content %s", page.content())
