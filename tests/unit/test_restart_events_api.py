# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for the pre_restart and post_restart events."""

import copy
import pathlib

import pytest
from ops import pebble, testing

from paas_charm.exceptions import RestartFailedError
from tests.unit.conftest import postgresql_relation
from tests.unit.test_restart_events.src import charm as test_charm
from tests.unit.test_restart_events.src.charm import (
    ActiveStatusErrorCharm,
    AppSubclassCharm,
    BlockedPreRestartCharm,
    DeferringCharm,
    ExtendedEventsCharm,
    FailedPostRestartCharm,
    FailedPreRestartCharm,
    InvalidConfigPreRestartCharm,
    LayerAmendingCharm,
    RelationErrorPreRestartCharm,
    RestartEventsCharm,
    RestartFailedPostRestartCharm,
    RestartHookErrorPostRestartCharm,
    UnitOnlyStatusPostRestartCharm,
    WaitingErrorPreRestartCharm,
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
    test_charm.failing["active"] = True
    yield
    test_charm.calls.clear()
    test_charm.failing["active"] = True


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
    assert out.unit_status == testing.BlockedStatus(
        "example-db: the external service is not reachable"
    )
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


def test_relation_error_blocks_with_the_relation_name(context_factory, tmp_path):
    """
    act: trigger a restart with a pre_restart observer that raises a subclass of RelationError.
    assert: the unit is blocked with the relation name and the message, and the workload is
    not restarted.
    """
    context = context_factory(RelationErrorPreRestartCharm)

    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert out.unit_status == testing.BlockedStatus(
        "example-db: the external service is not reachable"
    )
    container = out.get_container(CONTAINER_NAME)
    assert container.service_statuses[SERVICE_NAME] == pebble.ServiceStatus.INACTIVE


def test_waiting_error_is_retried_at_update_status(context_factory, tmp_path):
    """
    arrange: a pre_restart observer raises a RestartBlockedError subclass that asks for waiting.
    act: trigger a restart, then run update-status once the condition has cleared.
    assert: the first restart is stopped with a waiting status; update-status restarts the
    workload and the unit becomes active.
    """
    context = context_factory(WaitingErrorPreRestartCharm)
    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert out.unit_status == testing.WaitingStatus("waiting for the workload files")
    container = out.get_container(CONTAINER_NAME)
    assert container.service_statuses[SERVICE_NAME] == pebble.ServiceStatus.INACTIVE
    assert not test_charm.calls

    test_charm.failing["active"] = False
    out = context.run(context.on.update_status(), out)

    assert test_charm.calls == [PRE_RESTART_RECORD, POST_RESTART_RECORD]
    assert out.unit_status == testing.ActiveStatus()
    container = out.get_container(CONTAINER_NAME)
    assert container.service_statuses[SERVICE_NAME] == pebble.ServiceStatus.ACTIVE


def test_update_status_does_not_restart_after_a_successful_restart(context_factory, tmp_path):
    """
    arrange: a restart was stopped by an error and then succeeded.
    act: run update-status.
    assert: update-status does not restart the workload again.
    """
    context = context_factory(WaitingErrorPreRestartCharm)
    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))
    test_charm.failing["active"] = False
    out = context.run(context.on.update_status(), out)
    test_charm.calls.clear()

    context.run(context.on.update_status(), out)

    assert not test_charm.calls


def test_restart_hook_error_from_post_restart_blocks(context_factory, tmp_path):
    """
    act: trigger a restart with a post_restart observer that raises RestartBlockedError.
    assert: the unit and the application are blocked with the message of the error.
    """
    context = context_factory(RestartHookErrorPostRestartCharm)

    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert out.unit_status == testing.BlockedStatus("the application bootstrap failed")
    assert out.app_status == testing.BlockedStatus("the application bootstrap failed")


def test_error_asking_for_active_status_blocks(context_factory, tmp_path):
    """
    act: trigger a restart with an observer that raises an error whose status class is active.
    assert: the framework blocks the unit instead.
    """
    context = context_factory(ActiveStatusErrorCharm)

    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert out.unit_status == testing.BlockedStatus("this must not look active")


@pytest.mark.parametrize(
    "charm_type",
    [
        pytest.param(BlockedPreRestartCharm, id="RelationDataError"),
        pytest.param(InvalidConfigPreRestartCharm, id="CharmConfigInvalidError"),
        pytest.param(RelationErrorPreRestartCharm, id="RelationError"),
        pytest.param(WaitingErrorPreRestartCharm, id="RestartBlockedError-pre"),
        pytest.param(RestartHookErrorPostRestartCharm, id="RestartBlockedError-post"),
    ],
)
def test_caught_errors_leave_no_restart_event_behind(context_factory, tmp_path, charm_type):
    """
    act: trigger a restart with an observer that raises an error the framework handles.
    assert: no restart event is left in storage, so ops does not run the observers again at
    the start of the next hook, outside of any restart.
    """
    context = context_factory(charm_type)

    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert not out.deferred


def test_restart_failed_error_fails_the_hook(context_factory, tmp_path):
    """
    act: trigger a restart with a post_restart observer that raises RestartFailedError.
    assert: the hook fails with the error, so Juju puts the unit in error state.
    """
    context = context_factory(RestartFailedPostRestartCharm)

    with pytest.raises(testing.errors.UncaughtCharmError) as exc_info:
        context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))

    assert isinstance(exc_info.value.__cause__, RestartFailedError)


def test_relation_data_error_from_observer_is_retried(context_factory, tmp_path):
    """
    arrange: a pre_restart observer raises RelationDataError.
    act: trigger a restart, then run update-status.
    assert: update-status tries the restart again, like for any RelationError.
    """
    context = context_factory(BlockedPreRestartCharm)
    out = context.run(context.on.config_changed(), testing.State(**_base_state(tmp_path)))
    stored = next(s for s in out.stored_states if s.name == "_restart_state")

    assert stored.content["stopped"] is True
