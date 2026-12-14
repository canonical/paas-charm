# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Go charm unit tests for the generic app module."""

import pathlib
from unittest.mock import MagicMock

import pytest

from paas_charm.app import App, WorkloadConfig
from paas_charm.charm_state import CharmState
from paas_charm.go.charm import GoConfig
from paas_charm.rabbitmq import PaaSRabbitMQRelationData, RabbitMQRelation
from paas_charm.valkey import ValkeyRelation, ValkeyResponseModel


def valkey_relation():
    valkey = MagicMock()
    valkey.gen_environment.return_value = ValkeyRelation._generate_valkey_env(
        ValkeyResponseModel(endpoints="valkey://10.1.88.132:6379")
    )
    return valkey


def rabbitmq_relation():
    rabbitmq = MagicMock()
    rabbitmq.gen_environment.return_value = RabbitMQRelation._generate_rabbitmq_env(
        PaaSRabbitMQRelationData(
            vhost="/",
            port=5672,
            hostname="rabbitmq.example.com",
            username="go-app",
            password="test-password",
        )
    )
    return rabbitmq


@pytest.mark.parametrize(
    "set_env, user_defined_config, framework_config, integrations, custom_relations, expected",
    [
        pytest.param(
            {},
            {"otherconfig": "othervalue"},
            {},
            None,
            None,  # custom_relations
            {
                "PORT": "8080",
                "METRICS_PORT": "8080",
                "METRICS_PATH": "/metrics",
                "APP_SECRET_KEY": "foobar",
                "APP_OTHERCONFIG": "othervalue",
                "APP_BASE_URL": "https://paas.example.com",
            },
        ),
        pytest.param(
            {"JUJU_CHARM_HTTP_PROXY": "http://proxy.test"},
            {"extra-config": "extravalue"},
            {"app-secret-key": "notfoobar"},
            None,
            [valkey_relation(), rabbitmq_relation()],  # custom_relations
            {
                "PORT": "8080",
                "METRICS_PORT": "8080",
                "METRICS_PATH": "/metrics",
                "APP_SECRET_KEY": "notfoobar",
                "APP_EXTRA-CONFIG": "extravalue",
                "APP_BASE_URL": "https://paas.example.com",
                "HTTP_PROXY": "http://proxy.test",
                "http_proxy": "http://proxy.test",
                "VALKEY_DB_CONNECT_STRING": "valkey://10.1.88.132:6379",
                "VALKEY_DB_FRAGMENT": "",
                "VALKEY_DB_HOSTNAME": "10.1.88.132",
                "VALKEY_DB_NETLOC": "10.1.88.132:6379",
                "VALKEY_DB_PARAMS": "",
                "VALKEY_DB_PATH": "",
                "VALKEY_DB_PORT": "6379",
                "VALKEY_DB_QUERY": "",
                "VALKEY_DB_SCHEME": "valkey",
                "VALKEY_DB_READ_ONLY_ENDPOINTS": "",
                "VALKEY_DB_SENTINEL_ENDPOINTS": "",
                "VALKEY_MODE": "",
                "VALKEY_VERSION": "",
                "RABBITMQ_HOSTNAME": "rabbitmq.example.com",
                "RABBITMQ_PASSWORD": "test-password",
                "RABBITMQ_USERNAME": "go-app",
                "RABBITMQ_VHOST": "/",
                "RABBITMQ_CONNECT_STRING": "amqp://go-app:test-password@rabbitmq.example.com:5672/%2F",
                "RABBITMQ_FRAGMENT": "",
                "RABBITMQ_NETLOC": "go-app:test-password@rabbitmq.example.com:5672",
                "RABBITMQ_PARAMS": "",
                "RABBITMQ_PATH": "/%2F",
                "RABBITMQ_PORT": "5672",
                "RABBITMQ_QUERY": "",
                "RABBITMQ_SCHEME": "amqp",
            },
        ),
    ],
)
def test_go_environment_vars(
    monkeypatch,
    set_env,
    user_defined_config,
    framework_config,
    integrations,
    custom_relations,
    expected,
    container_name,
):
    """
    arrange: set juju charm generic app with distinct combinations of configuration.
    act: generate a go environment.
    assert: environment generated should contain proper proxy environment variables.
    """
    for set_env_name, set_env_value in set_env.items():
        monkeypatch.setenv(set_env_name, set_env_value)

    framework_name = "go"
    framework_config = GoConfig.model_validate(framework_config)
    base_dir = pathlib.Path("/app")
    workload_config = WorkloadConfig(
        framework=framework_name,
        container_name=container_name,
        port=framework_config.port,
        base_dir=base_dir,
        app_dir=base_dir,
        state_dir=base_dir / "state",
        service_name=framework_name,
        metrics_path="/metrics",
        unit_name="go/0",
    )

    charm_state = CharmState(
        framework="go",
        secret_key="foobar",
        is_secret_key_ready=True,
        framework_config=framework_config.dict(exclude_none=True),
        base_url="https://paas.example.com",
        user_defined_config=user_defined_config,
        integrations=integrations,
        custom_relations=custom_relations,
    )

    app = App(
        container=MagicMock(),
        charm_state=charm_state,
        workload_config=workload_config,
        database_migration=MagicMock(),
        framework_config_prefix="",
    )
    env = app.gen_environment()
    assert env == expected
