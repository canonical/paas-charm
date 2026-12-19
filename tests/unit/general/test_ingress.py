# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for multiple ingress relations."""

import json
from dataclasses import replace
from secrets import token_hex

from ops import testing

from examples.django.charm.src.charm import DjangoCharm
from examples.flask.charm.src.charm import FlaskCharm
from paas_charm.paas_config import IngressRelationConfig, PaasConfig
from tests.unit.general.test_oauth import OAUTH_RELATION_DATA_EXAMPLE

INGRESS_REQUIREMENT = {"interface": "ingress", "optional": True, "limit": 1}


def _ingress_relation(endpoint: str, url: str | None = None) -> testing.Relation:
    """Build an ingress relation fixture for the given endpoint."""
    remote_app_data = {"ingress": json.dumps({"url": url})} if url is not None else {}
    return testing.Relation(
        endpoint=endpoint,
        interface="ingress",
        remote_app_data=remote_app_data,
    )


def test_multiple_ingress_relations_publish_per_endpoint_config(context_factory, flask_base_state):
    """
    arrange: relate the primary ingress and two secondary ingresses with different ports.
    act: reconcile the charm on config-changed.
    assert: each relation publishes its own port, all ports are opened and prefixes are
        stripped. Only the primary ingress drives the base URL.
    """
    paas_config = PaasConfig(
        relations={
            "metrics-ingress": IngressRelationConfig(port=9102),
            "admin-ingress": IngressRelationConfig(port=9090),
        }
    )
    context = context_factory(
        FlaskCharm,
        paas_config=paas_config,
        requires={
            "metrics-ingress": INGRESS_REQUIREMENT,
            "admin-ingress": INGRESS_REQUIREMENT,
        },
    )
    primary = _ingress_relation("ingress", "https://app.example.com/")
    metrics = _ingress_relation("metrics-ingress", "https://metrics.example.com/")
    admin = _ingress_relation("admin-ingress", "https://admin.example.com/")
    flask_base_state["relations"].extend([primary, metrics, admin])

    out = context.run(context.on.config_changed(), testing.State(**flask_base_state))

    assert out.unit_status == testing.ActiveStatus()
    assert out.opened_ports == {
        testing.TCPPort(8000),
        testing.TCPPort(9090),
        testing.TCPPort(9102),
    }

    primary_data = out.get_relation(primary.id).local_app_data
    assert json.loads(primary_data["port"]) == 8000
    assert json.loads(primary_data["strip-prefix"]) is True

    metrics_data = out.get_relation(metrics.id).local_app_data
    assert json.loads(metrics_data["port"]) == 9102
    assert json.loads(metrics_data["strip-prefix"]) is True

    admin_data = out.get_relation(admin.id).local_app_data
    assert json.loads(admin_data["port"]) == 9090
    assert json.loads(admin_data["strip-prefix"]) is True

    env = out.get_container("app").plan.services["flask"].environment
    assert env["FLASK_BASE_URL"] == "https://app.example.com/"


def test_secondary_ingress_does_not_drive_base_url_or_oauth(context_factory, flask_base_state):
    """
    arrange: relate only a secondary ingress, then add an OAuth relation.
    act: reconcile the charm on the ingress and OAuth relation changes.
    assert: the base URL stays the service URL and OAuth blocks for the missing primary ingress.
    """
    paas_config = PaasConfig(relations={"metrics-ingress": IngressRelationConfig(port=9102)})
    context = context_factory(
        FlaskCharm,
        paas_config=paas_config,
        requires={"metrics-ingress": INGRESS_REQUIREMENT},
    )

    metrics = _ingress_relation("metrics-ingress", "https://metrics.example.com/")
    flask_base_state["relations"].append(metrics)

    out = context.run(context.on.relation_changed(metrics), testing.State(**flask_base_state))

    assert out.unit_status == testing.ActiveStatus()
    env = out.get_container("app").plan.services["flask"].environment
    assert env["FLASK_BASE_URL"] == f"http://{context.app_name}.{out.model.name}:8000"

    secret = testing.Secret(tracked_content={"secret": token_hex(16)})
    oidc = testing.Relation(
        endpoint="oidc",
        interface="oauth",
        remote_app_data={**OAUTH_RELATION_DATA_EXAMPLE, "client_secret_id": secret.id},
    )
    blocked = context.run(
        context.on.relation_changed(oidc),
        replace(out, relations=out.relations | {oidc}, secrets=out.secrets | {secret}),
    )
    assert blocked.unit_status == testing.BlockedStatus(
        "Ingress relation is required for OIDC to work correctly!"
    )


def test_update_status_refreshes_all_ingress_relations(context_factory, flask_base_state):
    """
    arrange: relate the primary and a secondary ingress.
    act: fire update-status.
    assert: the auto data is refreshed on both ingress relations.
    """
    paas_config = PaasConfig(relations={"metrics-ingress": IngressRelationConfig(port=9102)})
    context = context_factory(
        FlaskCharm,
        paas_config=paas_config,
        requires={"metrics-ingress": INGRESS_REQUIREMENT},
    )
    primary = _ingress_relation("ingress", "https://app.example.com/")
    metrics = _ingress_relation("metrics-ingress", "https://metrics.example.com/")
    flask_base_state["relations"].extend([primary, metrics])

    out = context.run(context.on.update_status(), testing.State(**flask_base_state))

    assert json.loads(out.get_relation(primary.id).local_app_data["port"]) == 8000
    assert json.loads(out.get_relation(metrics.id).local_app_data["port"]) == 9102
    assert "ip" in out.get_relation(primary.id).local_unit_data
    assert "ip" in out.get_relation(metrics.id).local_unit_data


def test_django_allowed_hosts_includes_all_ready_ingresses(context_factory, django_base_state):
    """
    arrange: relate the primary and a secondary ingress to a Django charm.
    act: reconcile the charm on config-changed.
    assert: ALLOWED_HOSTS includes the hostnames of both ingresses.
    """
    paas_config = PaasConfig(relations={"admin-ingress": IngressRelationConfig(port=9090)})
    context = context_factory(
        DjangoCharm,
        paas_config=paas_config,
        requires={"admin-ingress": {"interface": "ingress", "optional": True, "limit": 1}},
    )
    primary = _ingress_relation("ingress", "https://app.example.com/")
    admin = _ingress_relation("admin-ingress", "https://admin.example.com/")
    django_base_state["relations"].extend([primary, admin])

    out = context.run(context.on.config_changed(), testing.State(**django_base_state))

    assert out.unit_status == testing.ActiveStatus()
    env = out.get_container("app").plan.services["django"].environment
    allowed_hosts = json.loads(env["DJANGO_ALLOWED_HOSTS"])
    assert "app.example.com" in allowed_hosts
    assert "admin.example.com" in allowed_hosts


def test_ingress_ports_opened_only_when_related(context_factory, flask_base_state):
    """
    arrange: configure a secondary ingress port without relating the endpoint.
    act: reconcile, relate the secondary ingress, then break the relation.
    assert: the secondary port is opened only while the relation is active.
    """
    paas_config = PaasConfig(relations={"metrics-ingress": IngressRelationConfig(port=9102)})
    context = context_factory(
        FlaskCharm,
        paas_config=paas_config,
        requires={"metrics-ingress": INGRESS_REQUIREMENT},
    )

    out = context.run(context.on.config_changed(), testing.State(**flask_base_state))
    assert out.unit_status == testing.ActiveStatus()
    assert out.opened_ports == {testing.TCPPort(8000)}

    metrics = _ingress_relation("metrics-ingress", "https://metrics.example.com/")
    related = context.run(
        context.on.relation_changed(metrics),
        replace(out, relations=out.relations | {metrics}),
    )
    assert related.unit_status == testing.ActiveStatus()
    assert related.opened_ports == {testing.TCPPort(8000), testing.TCPPort(9102)}

    broken = context.run(
        context.on.relation_broken(related.get_relation(metrics.id)),
        related,
    )
    assert broken.unit_status == testing.ActiveStatus()
    assert broken.opened_ports == {testing.TCPPort(8000)}


def test_multiple_ingress_relations_same_explicit_port(context_factory, flask_base_state):
    """
    arrange: relate the primary ingress and two secondary ingresses that share one port.
    act: reconcile the charm on config-changed.
    assert: the secondary ingresses publish the shared port, the primary keeps the application
        port, and the shared port is opened once.
    """
    paas_config = PaasConfig(
        relations={
            "metrics-ingress": IngressRelationConfig(port=9102),
            "admin-ingress": IngressRelationConfig(port=9102),
        }
    )
    context = context_factory(
        FlaskCharm,
        paas_config=paas_config,
        requires={
            "metrics-ingress": INGRESS_REQUIREMENT,
            "admin-ingress": INGRESS_REQUIREMENT,
        },
    )
    primary = _ingress_relation("ingress", "https://app.example.com/")
    metrics = _ingress_relation("metrics-ingress", "https://metrics.example.com/")
    admin = _ingress_relation("admin-ingress", "https://admin.example.com/")
    flask_base_state["relations"].extend([primary, metrics, admin])

    out = context.run(context.on.config_changed(), testing.State(**flask_base_state))

    assert out.unit_status == testing.ActiveStatus()
    assert out.opened_ports == {testing.TCPPort(8000), testing.TCPPort(9102)}
    assert json.loads(out.get_relation(primary.id).local_app_data["port"]) == 8000
    assert json.loads(out.get_relation(metrics.id).local_app_data["port"]) == 9102
    assert json.loads(out.get_relation(admin.id).local_app_data["port"]) == 9102


def test_multiple_ingress_relations_default_port_fallback(context_factory, flask_base_state):
    """
    arrange: relate the primary ingress and a secondary ingress that sets no port.
    act: reconcile the charm on config-changed.
    assert: both relations publish the workload port and only that port is opened.
    """
    paas_config = PaasConfig(relations={"metrics-ingress": IngressRelationConfig()})
    context = context_factory(
        FlaskCharm,
        paas_config=paas_config,
        requires={"metrics-ingress": INGRESS_REQUIREMENT},
    )
    primary = _ingress_relation("ingress", "https://app.example.com/")
    metrics = _ingress_relation("metrics-ingress", "https://metrics.example.com/")
    flask_base_state["relations"].extend([primary, metrics])

    out = context.run(context.on.config_changed(), testing.State(**flask_base_state))

    assert out.unit_status == testing.ActiveStatus()
    assert out.opened_ports == {testing.TCPPort(8000)}
    assert json.loads(out.get_relation(primary.id).local_app_data["port"]) == 8000
    assert json.loads(out.get_relation(metrics.id).local_app_data["port"]) == 8000


def test_secondary_ingress_port_closed_while_blocked(context_factory, flask_base_state):
    """
    arrange: relate the primary ingress, a secondary ingress and OAuth.
    act: remove the primary ingress, which blocks the charm, then remove the secondary ingress.
    assert: the secondary port stays open while its relation exists and closes once it is removed,
        even though the charm is blocked.
    """
    paas_config = PaasConfig(relations={"metrics-ingress": IngressRelationConfig(port=9102)})
    context = context_factory(
        FlaskCharm,
        paas_config=paas_config,
        requires={"metrics-ingress": INGRESS_REQUIREMENT},
    )
    primary = _ingress_relation("ingress", "https://app.example.com/")
    metrics = _ingress_relation("metrics-ingress", "https://metrics.example.com/")
    flask_base_state["relations"].extend([primary, metrics])
    out = context.run(context.on.config_changed(), testing.State(**flask_base_state))
    assert out.opened_ports == {testing.TCPPort(8000), testing.TCPPort(9102)}

    secret = testing.Secret(tracked_content={"secret": token_hex(16)})
    oidc = testing.Relation(
        endpoint="oidc",
        interface="oauth",
        remote_app_data={**OAUTH_RELATION_DATA_EXAMPLE, "client_secret_id": secret.id},
    )
    out = context.run(
        context.on.relation_changed(oidc),
        replace(out, relations=out.relations | {oidc}, secrets=out.secrets | {secret}),
    )
    assert out.unit_status == testing.ActiveStatus()

    out = context.run(
        context.on.relation_changed(out.get_relation(oidc.id)),
        replace(out, relations=out.relations - {out.get_relation(primary.id)}),
    )
    assert isinstance(out.unit_status, testing.BlockedStatus)
    assert testing.TCPPort(9102) in out.opened_ports

    out = context.run(
        context.on.relation_changed(out.get_relation(oidc.id)),
        replace(out, relations=out.relations - {out.get_relation(metrics.id)}),
    )
    assert isinstance(out.unit_status, testing.BlockedStatus)
    assert testing.TCPPort(9102) not in out.opened_ports
