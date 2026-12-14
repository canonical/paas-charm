# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""RabbitMQ lib wrapper unit tests."""

import dataclasses
from types import SimpleNamespace

import pytest
from ops import testing

from examples.flask.charm.src.charm import FlaskCharm
from paas_charm.charm import PaasCharm
from paas_charm.rabbitmq import PaaSRabbitMQRelationData, RabbitMQRelation, RabbitMQRequires


def _get_rabbitmq_relation(charm: PaasCharm) -> RabbitMQRelation:
    """Return the built-in RabbitMQRelation instance from a charm."""
    return next(
        relation for relation in charm._custom_relations if isinstance(relation, RabbitMQRelation)
    )


@pytest.mark.parametrize(
    "unit_data, paas_app_data, rabbitmq_app_data, expected_relation_data",
    [
        pytest.param(
            {},
            {},
            {},
            None,
            id="empty relation data",
        ),
        pytest.param(
            {"hostname": "testinghostname"},
            {"hostname": "testinghostname"},
            {},
            None,
            id="empty password",
        ),
        pytest.param(
            {"password": "testingvalue"},
            {"password": "testingvalue"},
            {},
            None,
            id="empty hostname",
        ),
        pytest.param(
            {"password": "testingvalue", "hostname": "testinghostname"},
            {},
            {},
            PaaSRabbitMQRelationData(
                vhost="/",
                port=5672,
                hostname="testinghostname",
                username="flask-k8s",
                password="testingvalue",
                amqp_uri="amqp://flask-k8s:testingvalue@testinghostname:5672/",
                hostnames=["testinghostname"],
                amqp_uris=["amqp://flask-k8s:testingvalue@testinghostname:5672/%2F"],
            ),
            id="unit relation data",
        ),
        pytest.param(
            {},
            {},
            {"password": "testingvalue", "hostname": "testinghostname"},
            PaaSRabbitMQRelationData(
                vhost="/",
                port=5672,
                hostname="testinghostname",
                username="flask-k8s",
                password="testingvalue",
                amqp_uri="amqp://flask-k8s:testingvalue@testinghostname:5672/",
                hostnames=["testinghostname"],
                amqp_uris=["amqp://flask-k8s:testingvalue@testinghostname:5672/%2F"],
            ),
            id="app relation data",
        ),
    ],
)
def test_rabbitmq_get_relation_data(
    context_factory,
    flask_base_state: dict,
    unit_data: dict | None,
    rabbitmq_app_data: dict | None,
    paas_app_data: dict | None,
    expected_relation_data: PaaSRabbitMQRelationData | None,
):
    """
    arrange: given RabbitMQ relation data.
    act: when RabbitMQ get_relation_data is called.
    assert: expected relation data is returned.
    """
    relation = testing.Relation(
        endpoint="rabbitmq",
        interface="rabbitmq",
        local_app_data=paas_app_data,
        remote_app_data=rabbitmq_app_data,
        remote_units_data={0: unit_data},
    )
    flask_base_state["relations"].append(relation)
    context = context_factory(FlaskCharm)
    with context(
        context.on.relation_changed(relation), testing.State(**flask_base_state)
    ) as manager:
        assert _get_rabbitmq_relation(manager.charm).get_relation_data() == expected_relation_data


class _FakeUnit:  # pylint: disable=too-few-public-methods
    """A remote unit; hashed by identity, like ops.Unit."""

    def __init__(self, name: str):
        """Create the fake unit.

        Args:
            name: the unit name.
        """
        self.name = name


@pytest.mark.parametrize(
    "order",
    [
        pytest.param([0, 1], id="rabbitmq/2 first"),
        pytest.param([1, 0], id="rabbitmq/10 first"),
    ],
)
def test_rabbitmq_relation_data_ignores_unit_order(
    monkeypatch, context_factory, flask_base_state: dict, order: list[int]
):
    """
    arrange: given RabbitMQ units with different hostnames, iterated in a fixed order.
    act: when RabbitMQ get_relation_data is called.
    assert: the hostnames and the selected hostname follow the unit numbers, whatever the order.
    """
    units = [_FakeUnit("rabbitmq/2"), _FakeUnit("rabbitmq/10")]
    remote_app = object()
    fake_relation = SimpleNamespace(
        units=[units[index] for index in order],
        app=remote_app,
        data={
            units[0]: {"password": "testingvalue", "hostname": "mq-2"},
            units[1]: {"password": "testingvalue", "hostname": "mq-10"},
            remote_app: {},
        },
    )
    context = context_factory(FlaskCharm)
    with context(context.on.update_status(), testing.State(**flask_base_state)) as manager:
        with monkeypatch.context() as patch:
            patch.setattr(RabbitMQRequires, "_rabbitmq_rel", property(lambda _: fake_relation))
            relation_data = _get_rabbitmq_relation(manager.charm).get_relation_data()

    assert relation_data is not None
    assert relation_data.hostnames == ["mq-2", "mq-10"]
    assert relation_data.hostname == "mq-2"
    assert relation_data.amqp_uris == [
        "amqp://flask-k8s:testingvalue@mq-2:5672/%2F",
        "amqp://flask-k8s:testingvalue@mq-10:5672/%2F",
    ]


def _replace_rabbitmq_data(
    state: testing.State, relation: testing.Relation, remote_app_data: dict[str, str]
) -> tuple[testing.State, testing.Relation]:
    """Return the state and relation with updated RabbitMQ provider data."""
    updated = dataclasses.replace(state.get_relation(relation.id), remote_app_data=remote_app_data)
    relations = [updated if r.id == relation.id else r for r in state.relations]
    return dataclasses.replace(state, relations=relations), updated


def test_rabbitmq_relation_data_withdrawn_blocks(
    flask_context, flask_base_state: dict, container_name: str
) -> None:
    """
    arrange: A RabbitMQ relation with complete provider data reconciled to ActiveStatus.
    act: Emit relation-changed after the provider withdraws its hostname and password.
    assert: The charm reconciles to BlockedStatus instead of keeping the stale environment.
    """
    relation = testing.Relation(
        endpoint="rabbitmq",
        interface="rabbitmq",
        remote_app_data={"hostname": "rabbitmq.example.com", "password": "test-password"},
    )
    flask_base_state["relations"].append(relation)

    out = flask_context.run(
        flask_context.on.config_changed(),
        testing.State(**flask_base_state),
    )
    assert out.unit_status == testing.ActiveStatus()
    assert "RABBITMQ_PASSWORD" in (
        out.get_container(container_name).plan.services["flask"].environment
    )

    state, withdrawn = _replace_rabbitmq_data(out, relation, {})
    out = flask_context.run(flask_context.on.relation_changed(withdrawn), state)

    assert out.unit_status == testing.BlockedStatus(
        "RelationDataError: RabbitMQ relation data is not ready"
    )


def test_rabbitmq_relation_credentials_change_updates_environment(
    flask_context, flask_base_state: dict, container_name: str
) -> None:
    """
    arrange: A RabbitMQ relation with complete provider data reconciled to ActiveStatus.
    act: Emit relation-changed after the provider rotates the password.
    assert: The charm reconciles the new credentials into the workload environment.
    """
    relation = testing.Relation(
        endpoint="rabbitmq",
        interface="rabbitmq",
        remote_app_data={"hostname": "rabbitmq.example.com", "password": "test-password"},
    )
    flask_base_state["relations"].append(relation)

    out = flask_context.run(
        flask_context.on.config_changed(),
        testing.State(**flask_base_state),
    )
    assert out.unit_status == testing.ActiveStatus()

    state, rotated = _replace_rabbitmq_data(
        out,
        relation,
        {"hostname": "rabbitmq.example.com", "password": "rotated-password"},
    )
    out = flask_context.run(flask_context.on.relation_changed(rotated), state)

    assert out.unit_status == testing.ActiveStatus()
    environment = out.get_container(container_name).plan.services["flask"].environment
    assert environment["RABBITMQ_PASSWORD"] == "rotated-password"
