# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for the pre_restart and post_restart events."""

import copy
import pathlib

import pytest
from ops import pebble, testing

from tests.unit.conftest import postgresql_relation
from tests.unit.test_restart_events.src import charm as test_charm
from tests.unit.test_restart_events.src.charm import (
    AppSubclassCharm,
    BlockedPreRestartCharm,
    DeferringCharm,
    ExtendedEventsCharm,
    FailedPostRestartCharm,
    FailedPreRestartCharm,
    InvalidConfigPreRestartCharm,
    LayerAmendingCharm,
    RestartEventsCharm,
    UnitOnlyStatusPostRestartCharm,
    WaitingPostRestartCharm,
)

CONTAINER_NAME = "app"
SERVICE_NAME = "test"
MARKER_PATH = pathlib.Path("app/restart-marker")
TEST_LAYER = {
    "services": {
        SERVICE_NAME: {
            "override": "replace",
            "startup": "enabled",
            "command": "test-command",
            "user": "_daemon_",
        }
    }
}
PRE_RESTART_RECORD = (
    "pre_restart: service=INACTIVE, migrations=PENDING, marker=False,"
    " unit_status=MaintenanceStatus, port=8080, app_dir=/app,"
    " secret_key_in_environment=True, base_url=http://paas-test-k8s.test-model:8080"
)
POST_RESTART_RECORD = (
    "post_restart: service=ACTIVE, migrations=COMPLETED, marker=True,"
    " unit_status=MaintenanceStatus, port=8080, app_dir=/app,"
    " secret_key_in_environment=True, base_url=http://paas-test-k8s.test-model:8080"
)


def _base_state(
    tmp_path: pathlib.Path,
    *,
    with_migration: bool = True,
    leader: bool = True,
    can_connect: bool = True,
):
    """Return a state whose workload service has not been started yet."""
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    execs = set()
    if with_migration:
        (app_dir / "migrate.sh").touch()
        execs.add(testing.Exec(command_prefix=["bash"], return_code=0))
    return {
        "leader": leader,
        "secrets": [
            testing.Secret(tracked_content={"value": "test"}, label="app-secret-key", owner="app")
        ],
        "relations": [
            testing.PeerRelation("peers"),
            postgresql_relation("test-database"),
        ],
        "containers": {
            testing.Container(
                name=CONTAINER_NAME,
                can_connect=can_connect,
                mounts={"app": testing.Mount(location="/app", source=app_dir)},
                execs=execs,
                service_statuses={SERVICE_NAME: pebble.ServiceStatus.INACTIVE},
                _base_plan=copy.deepcopy(TEST_LAYER),
            )
        },
        "model": testing.Model(name="test-model"),
    }


@pytest.fixture(autouse=True)
def _clear_calls():
    """Clear the module-level recorder before and after each test."""
    test_charm.calls.clear()
    yield
    test_charm.calls.clear()


def test_restart_events_run_once_in_order(context_factory, tmp_path):
    """
    act: trigger a restart with a migration script present.
    assert: pre_restart runs before the migrations and before the service starts,
    post_restart runs after both, and each runs exactly once.
    """
    state = _base_state(tmp_path, with_migration=True)
    context = context_factory(RestartEventsCharm)
    out = context.run(context.on.config_changed(), testing.State(**state))

    assert test_charm.calls == [PRE_RESTART_RECORD, POST_RESTART_RECORD]
    container = out.get_container(CONTAINER_NAME)
    assert container.service_statuses[SERVICE_NAME] == pebble.ServiceStatus.ACTIVE
    marker = container.get_filesystem(context).joinpath(MARKER_PATH)
    assert marker.read_text() == "written before the restart"
    assert out.unit_status == testing.ActiveStatus()
    assert out.app_status == testing.ActiveStatus()


def test_pre_restart_observer_can_amend_the_layer_before_the_replan(context_factory, tmp_path):
    """
    act: trigger a restart with a pre_restart observer that adds a Pebble layer.
    assert: the amendment is part of the plan when post_restart runs and keeps the
    rest of the service definition, so one replan applies it.
    """
    context = context_factory(LayerAmendingCharm)
    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert test_charm.calls == ["post_restart: amended=yes"]
    service = out.get_container(CONTAINER_NAME).plan.services[SERVICE_NAME]
    assert service.environment.get("AMENDED") == "yes"
    assert service.command == "test-command"
    assert out.unit_status == testing.ActiveStatus()


def test_events_are_not_emitted_when_the_workload_cannot_restart(context_factory, tmp_path):
    """
    arrange: the workload container is not connectable.
    act: trigger a reconcile.
    assert: the charm waits for the container and emits no restart event.
    """
    state = _base_state(tmp_path, can_connect=False)
    context = context_factory(RestartEventsCharm)

    out = context.run(context.on.config_changed(), testing.State(**state))

    assert not test_charm.calls
    assert out.unit_status == testing.WaitingStatus("Waiting for pebble ready")


def test_pre_restart_relation_data_error_blocks_and_stops_the_restart(context_factory, tmp_path):
    """
    act: trigger a restart with a pre_restart observer that raises RelationDataError.
    assert: the unit is blocked and the workload service is not restarted.
    """
    context = context_factory(BlockedPreRestartCharm)

    out = context.run(
        context.on.config_changed(), testing.State(**_base_state(tmp_path, with_migration=True))
    )

    assert not test_charm.calls
    assert out.unit_status == testing.BlockedStatus("the external service is not reachable")
    container = out.get_container(CONTAINER_NAME)
    assert container.service_statuses[SERVICE_NAME] == pebble.ServiceStatus.INACTIVE
    assert not container.get_filesystem(context).joinpath(MARKER_PATH).exists()


def test_pre_restart_config_error_blocks_and_stops_the_restart(context_factory, tmp_path):
    """
    act: trigger a restart with a pre_restart observer that raises CharmConfigInvalidError.
    assert: the unit is blocked and the workload service is not restarted.
    """
    context = context_factory(InvalidConfigPreRestartCharm)

    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert out.unit_status == testing.BlockedStatus("the certificate file cannot be written")
    assert (
        out.get_container(CONTAINER_NAME).service_statuses[SERVICE_NAME]
        == pebble.ServiceStatus.INACTIVE
    )


def test_failed_pre_restart_observer_fails_the_hook(context_factory, tmp_path):
    """
    act: trigger a restart with a pre_restart observer that raises an unexpected error.
    assert: the hook fails, post_restart is not emitted and the service is not restarted.
    """
    context = context_factory(FailedPreRestartCharm)

    with pytest.raises(testing.errors.UncaughtCharmError) as exc_info:
        context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert "unexpected failure" in str(exc_info.value)
    assert not test_charm.calls


def test_failed_post_restart_observer_fails_the_hook(context_factory, tmp_path):
    """
    act: trigger a restart with a post_restart observer that raises an unexpected error.
    assert: the hook fails after the service was restarted, and the unit is not set to active.
    """
    context = context_factory(FailedPostRestartCharm)

    with pytest.raises(testing.errors.UncaughtCharmError) as exc_info:
        context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert "unexpected failure" in str(exc_info.value)
    assert test_charm.calls == [PRE_RESTART_RECORD, POST_RESTART_RECORD]


def test_post_restart_observer_status_is_kept(context_factory, tmp_path):
    """
    act: trigger a restart with a post_restart observer that sets a waiting status.
    assert: the status is kept and the unit is not set to active.
    """
    context = context_factory(WaitingPostRestartCharm)

    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert test_charm.calls == [PRE_RESTART_RECORD, POST_RESTART_RECORD]
    assert out.unit_status == testing.WaitingStatus("Waiting for the application to answer")
    assert out.app_status == testing.WaitingStatus("Waiting for the application to answer")


def test_post_restart_observer_unit_status_is_kept(context_factory, tmp_path):
    """
    act: trigger a restart with a post_restart observer that sets only the unit status.
    assert: the unit status is kept and the application status is left alone.
    """
    context = context_factory(UnitOnlyStatusPostRestartCharm)

    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert out.unit_status == testing.BlockedStatus("application bootstrap failed")
    assert out.app_status == testing.MaintenanceStatus("Preparing service for restart")


def test_restart_event_cannot_be_deferred(context_factory, tmp_path):
    """
    act: trigger a restart with a post_restart observer that calls defer().
    assert: the event refuses to be deferred and the hook fails.
    """
    context = context_factory(DeferringCharm)

    with pytest.raises(testing.errors.UncaughtCharmError) as exc_info:
        context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert "restart events cannot be deferred" in str(exc_info.value)


def test_non_leader_unit_becomes_active(context_factory, tmp_path):
    """
    arrange: the unit is not the leader.
    act: trigger a restart.
    assert: the unit becomes active without reading the application status.
    """
    context = context_factory(RestartEventsCharm)

    out = context.run(
        context.on.config_changed(), testing.State(**_base_state(tmp_path, leader=False))
    )

    assert test_charm.calls == [PRE_RESTART_RECORD, POST_RESTART_RECORD]
    assert out.unit_status == testing.ActiveStatus()


def test_charm_can_add_events_and_keep_the_restart_events(context_factory, tmp_path):
    """
    arrange: a charm that replaces ``on`` with the events of a library.
    act: trigger a restart and emit one of the library events.
    assert: the charm keeps the library events and also has the restart events.
    """
    state = _base_state(tmp_path)
    context = context_factory(ExtendedEventsCharm)
    out = context.run(context.on.config_changed(), testing.State(**state))
    assert test_charm.calls == [PRE_RESTART_RECORD, POST_RESTART_RECORD]

    with context(context.on.update_status(), out) as manager:
        manager.charm.on.something_happened.emit()

    assert test_charm.calls[-1] == "something_happened"


def test_app_subclass_that_overrides_restart_keeps_the_events(context_factory, tmp_path):
    """
    arrange: a charm whose App subclass overrides ``restart()`` with the old signature.
    act: trigger a restart.
    assert: the override still runs, the events are emitted, and the layer it adds is kept.
    """
    state = _base_state(tmp_path)
    context = context_factory(AppSubclassCharm)

    out = context.run(context.on.config_changed(), testing.State(**state))

    assert test_charm.calls == [PRE_RESTART_RECORD, POST_RESTART_RECORD]
    plan = out.get_container(CONTAINER_NAME).plan
    assert "alive" in plan.checks
    assert plan.services[SERVICE_NAME].command == "test-command"
