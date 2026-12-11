# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Charm unit tests for the http-proxy relation."""

import json
import pathlib

import pytest
from ops import testing

from examples.django.charm.src.charm import DjangoCharm
from examples.expressjs.charm.src.charm import ExpressJSCharm
from examples.fastapi.charm.src.charm import FastAPICharm
from examples.flask.charm.src.charm import FlaskCharm
from examples.go.charm.src.charm import GoCharm
from examples.springboot.charm.src.charm import SpringBootCharm
from paas_charm.app import App, WorkloadConfig
from paas_charm.charm_state import CharmState

HTTP_PROXY_URL = "http://squid.internal:3128"
REQUIRER_ID = "3fa2b8f4-2d4c-4b7a-9a3e-2f6f0c1d3b5a"


def _http_proxy_relation() -> testing.Relation:
    """Return a related http-proxy relation with a ready proxy response.

    Returns:
        A relation carrying the request the charm publishes on relation-joined and the
        ready response a proxy provider publishes.
    """
    return testing.Relation(
        endpoint="http-proxy",
        interface="http_proxy",
        local_app_data={
            "requests": json.dumps([{"requirer": REQUIRER_ID, "domains": [], "auth": []}])
        },
        remote_app_data={
            "responses": json.dumps(
                [
                    {
                        "requirer": REQUIRER_ID,
                        "status": "ready",
                        "auth": "none",
                        "http_proxy": HTTP_PROXY_URL,
                        "https_proxy": HTTP_PROXY_URL,
                    }
                ]
            )
        },
    )


@pytest.mark.parametrize(
    "framework_name, container_fixture_name",
    [
        pytest.param("django", "django_container_mock", id="django"),
        pytest.param("flask", "flask_container_mock", id="flask"),
        pytest.param("go", "go_container_mock", id="go"),
        pytest.param("springboot", "springboot_container_mock", id="springboot"),
        pytest.param("fastapi", "fastapi_container_mock", id="fastapi"),
        pytest.param("expressjs", "expressjs_container_mock", id="expressjs"),
    ],
)
def test_http_proxy_from_juju_environment(
    request,
    monkeypatch,
    framework_name,
    container_fixture_name,
    database_migration_mock,
):
    """
    arrange: set juju charm http proxy related environment variables.
    act: generate an environment.
    assert: environment generated should contain proper proxy environment variables.
    """
    container_mock = request.getfixturevalue(container_fixture_name)
    monkeypatch.setenv("JUJU_CHARM_HTTP_PROXY", "http://proxy.test")
    monkeypatch.setenv("JUJU_CHARM_HTTPS_PROXY", "http://proxy.test")
    monkeypatch.setenv("JUJU_CHARM_NO_PROXY", "127.0.0.1,localhost,::1")

    base_dir = pathlib.Path("/app")
    workload_config = WorkloadConfig(
        framework=framework_name,
        container_name="app",
        port=8080,
        base_dir=base_dir,
        app_dir=base_dir,
        state_dir=pathlib.Path("/tmp/paas-charm"),
        service_name=framework_name,
        unit_name=f"{framework_name}/0",
    )

    charm_state = CharmState(
        framework=framework_name,
        secret_key="foobar",
        is_secret_key_ready=True,
        framework_config={},
        base_url="https://paas.example.com",
        user_defined_config={},
    )

    app = App(
        container=container_mock,
        charm_state=charm_state,
        workload_config=workload_config,
        database_migration=database_migration_mock,
        framework_config_prefix="",
    )
    env = app.gen_environment()
    assert env == {
        "APP_SECRET_KEY": "foobar",
        "APP_BASE_URL": "https://paas.example.com",
        "METRICS_PORT": "8080",
        "METRICS_PATH": "/metrics",
        "HTTP_PROXY": "http://proxy.test",
        "HTTPS_PROXY": "http://proxy.test",
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "http_proxy": "http://proxy.test",
        "https_proxy": "http://proxy.test",
        "no_proxy": "127.0.0.1,localhost,::1",
    }


def test_http_proxy_relation_overrides_juju_environment(
    context_factory, flask_base_state, monkeypatch
):
    """
    arrange: set juju charm proxy environment variables and relate an http-proxy provider.
    act: run the relation-changed hook.
    assert: the relation proxy values win while the Juju no-proxy setting is kept.
    """
    monkeypatch.setenv("JUJU_CHARM_HTTP_PROXY", "http://proxy.test")
    monkeypatch.setenv("JUJU_CHARM_HTTPS_PROXY", "http://proxy.test")
    monkeypatch.setenv("JUJU_CHARM_NO_PROXY", "127.0.0.1,localhost,::1")
    relation = _http_proxy_relation()
    flask_base_state["relations"].append(relation)

    context = context_factory(FlaskCharm)
    out = context.run(context.on.relation_changed(relation), testing.State(**flask_base_state))

    env = out.get_container("app").plan.services["flask"].environment
    assert out.unit_status == testing.ActiveStatus()
    assert env["http_proxy"] == env["HTTP_PROXY"] == f"{HTTP_PROXY_URL}/"
    assert env["https_proxy"] == env["HTTPS_PROXY"] == f"{HTTP_PROXY_URL}/"
    assert env["no_proxy"] == env["NO_PROXY"] == "127.0.0.1,localhost,::1"


def test_http_proxy_relation_broken_drops_relation_environment(
    context_factory, flask_base_state, monkeypatch
):
    """
    arrange: set juju charm proxy environment variables and relate an http-proxy provider.
    act: run the relation-broken hook.
    assert: the workload falls back to the Juju proxy environment variables.
    """
    monkeypatch.setenv("JUJU_CHARM_HTTP_PROXY", "http://proxy.test")
    monkeypatch.setenv("JUJU_CHARM_HTTPS_PROXY", "http://proxy.test")
    relation = _http_proxy_relation()
    flask_base_state["relations"].append(relation)

    context = context_factory(FlaskCharm)
    out = context.run(context.on.relation_broken(relation), testing.State(**flask_base_state))

    env = out.get_container("app").plan.services["flask"].environment
    assert env["http_proxy"] == env["HTTP_PROXY"] == "http://proxy.test"
    assert env["https_proxy"] == env["HTTPS_PROXY"] == "http://proxy.test"
    assert "no_proxy" not in env


@pytest.mark.parametrize(
    "base_state, charm, config",
    [
        pytest.param("flask_base_state", FlaskCharm, {}, id="flask"),
        pytest.param("django_base_state", DjangoCharm, {}, id="django"),
        pytest.param(
            "fastapi_base_state",
            FastAPICharm,
            {
                "non-optional-string": "test",
            },
            id="fastapi",
        ),
        pytest.param("spring_boot_base_state", SpringBootCharm, {}, id="spring-boot"),
        pytest.param("go_base_state", GoCharm, {}, id="go"),
        pytest.param("expressjs_base_state", ExpressJSCharm, {}, id="expressjs"),
    ],
)
def test_blocked_status_when_proxy_unavailable(
    base_state: dict, charm, config: dict, request, context_factory
) -> None:
    """
    arrange: set the base state and add an empty http proxy relation.
    act: Run a config changed hook.
    assert: Workload charm should be blocked due to proxy values being unavailable.
    """

    base_state = request.getfixturevalue(base_state)
    base_state["config"] = config
    base_state["leader"] = True
    http_proxy_relation = testing.Relation(
        endpoint="http-proxy",
        interface="http_proxy",
        remote_app_data={},
    )
    base_state["relations"].append(http_proxy_relation)

    state = testing.State(**base_state)
    context = context_factory(charm)
    out = context.run(context.on.config_changed(), state)

    assert isinstance(out.unit_status, testing.BlockedStatus)
    assert "HTTP proxy relation data is unavailable" in out.unit_status.message
