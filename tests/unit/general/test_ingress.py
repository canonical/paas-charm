# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for multiple ingress relations."""

import json
from dataclasses import replace
from secrets import token_hex

import ops
from ops import testing

from examples.django.charm.src.charm import DjangoCharm
from examples.flask.charm.src.charm import FlaskCharm
from paas_charm.paas_config import IngressRelationConfig, PaasConfig
from tests.unit.general.test_oauth import OAUTH_RELATION_DATA_EXAMPLE


def _ingress_relation(endpoint: str, url: str | None = None) -> testing.Relation:
    """Build an ingress relation fixture for the given endpoint."""
    remote_app_data = {"ingress": json.dumps({"url": url})} if url is not None else {}
    return testing.Relation(
        endpoint=endpoint,
        interface="ingress",
        remote_app_data=remote_app_data,
    )


def test_multiple_ingress_relations_publish_per_endpoint_config(context_factory, flask_base_state):
    """Publish distinct port and strip-prefix settings per ingress endpoint and open all ports."""
    paas_config = PaasConfig(
        relations={
            "metrics-ingress": IngressRelationConfig(port=9102, strip_prefix=False),
            "admin-ingress": IngressRelationConfig(port=9090, strip_prefix=True),
        }
    )
    context = context_factory(
        FlaskCharm,
        paas_config=paas_config,
        requires={
            "admin-ingress": {"interface": "ingress", "optional": True, "limit": 1},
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
    assert json.loads(metrics_data.get("strip-prefix", "false")) is False

    admin_data = out.get_relation(admin.id).local_app_data
    assert json.loads(admin_data["port"]) == 9090
    assert json.loads(admin_data["strip-prefix"]) is True

    env = out.get_container("app").plan.services["flask"].environment
    assert env["FLASK_BASE_URL"] == "https://app.example.com/"


def test_secondary_ingress_does_not_drive_base_url_or_oauth(context_factory, flask_base_state):
    """Only the primary `ingress` endpoint drives BASE_URL and OAuth readiness."""
    paas_config = PaasConfig(
        relations={"metrics-ingress": IngressRelationConfig(port=9102, strip_prefix=False)}
    )
    context = context_factory(FlaskCharm, paas_config=paas_config)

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


def test_charm_without_primary_ingress_endpoint(context_factory, flask_base_state):
    """Charms with only custom-named ingress endpoints still reconcile and fall back for BASE_URL."""
    paas_config = PaasConfig(
        relations={"metrics-ingress": IngressRelationConfig(port=9102, strip_prefix=False)}
    )
    context = context_factory(
        FlaskCharm,
        paas_config=paas_config,
        requires={"ingress": None},
    )
    metrics = _ingress_relation("metrics-ingress", "https://metrics.example.com/")
    flask_base_state["relations"].append(metrics)

    out = context.run(context.on.config_changed(), testing.State(**flask_base_state))

    assert out.unit_status == testing.ActiveStatus()
    assert out.opened_ports == {testing.TCPPort(8000), testing.TCPPort(9102)}
    metrics_data = out.get_relation(metrics.id).local_app_data
    assert json.loads(metrics_data["port"]) == 9102
    assert json.loads(metrics_data.get("strip-prefix", "false")) is False
    env = out.get_container("app").plan.services["flask"].environment
    assert env["FLASK_BASE_URL"] == f"http://{context.app_name}.{out.model.name}:8000"


def test_charm_without_any_ingress_endpoints(context_factory, flask_base_state):
    """Charms declaring no ingress endpoints reconcile without errors."""
    context = context_factory(
        FlaskCharm,
        paas_config=PaasConfig(),
        requires={"ingress": None, "metrics-ingress": None},
    )

    out = context.run(context.on.config_changed(), testing.State(**flask_base_state))

    assert out.unit_status == testing.ActiveStatus()
    assert out.opened_ports == {testing.TCPPort(8000)}

    updated = context.run(context.on.update_status(), out)
    assert updated.unit_status == testing.ActiveStatus()


def test_update_status_refreshes_all_ingress_relations(context_factory, flask_base_state):
    """update-status refreshes auto data on every declared ingress relation."""
    paas_config = PaasConfig(
        relations={"metrics-ingress": IngressRelationConfig(port=9102, strip_prefix=False)}
    )
    context = context_factory(FlaskCharm, paas_config=paas_config)
    primary = _ingress_relation("ingress", "https://app.example.com/")
    metrics = _ingress_relation("metrics-ingress", "https://metrics.example.com/")
    flask_base_state["relations"].extend([primary, metrics])

    out = context.run(context.on.update_status(), testing.State(**flask_base_state))

    assert json.loads(out.get_relation(primary.id).local_app_data["port"]) == 8000
    assert json.loads(out.get_relation(metrics.id).local_app_data["port"]) == 9102
    assert "ip" in out.get_relation(primary.id).local_unit_data
    assert "ip" in out.get_relation(metrics.id).local_unit_data


def test_django_allowed_hosts_includes_all_ready_ingresses(context_factory, django_base_state):
    """Django ALLOWED_HOSTS includes hostnames from all ready ingress endpoints."""
    paas_config = PaasConfig(
        relations={"admin-ingress": IngressRelationConfig(port=9090, strip_prefix=False)}
    )
    context = context_factory(
        DjangoCharm,
        paas_config=paas_config,
        requires={"admin-ingress": {"interface": "ingress", "optional": True, "limit": 1}},
    )
    primary = _ingress_relation("ingress", "https://app.example.com/")
    admin = _ingress_relation("admin-ingress", "https://admin.example.com/")
    django_base_state["relations"].extend([primary, admin])

    out = context.run(context.on.config_changed(), testing.State(**django_base_state))

    assert out.unit_status == ops.ActiveStatus()
    env = out.get_container("app").plan.services["django"].environment
    allowed_hosts = json.loads(env["DJANGO_ALLOWED_HOSTS"])
    assert "app.example.com" in allowed_hosts
    assert "admin.example.com" in allowed_hosts
