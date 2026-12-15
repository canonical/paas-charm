# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Test charm classes for the restart events tests."""

import pathlib

import ops

from paas_charm.app import App
from paas_charm.charm import RestartEvent
from paas_charm.exceptions import (
    CharmConfigInvalidError,
    RelationDataError,
    RelationError,
    RestartBlockedError,
    RestartFailedError,
)
from tests.unit.test_charm.src.charm import TestCharm

SERVICE_NAME = "test"
MARKER_PATH = pathlib.Path("/app/restart-marker")

# Module-level recorder reset by the test suite before each scenario.
calls: list[str] = []
# Whether the observers of the error charms still raise. Reset by the test suite.
failing = {"active": True}


def record(phase: str, charm: TestCharm) -> None:
    """Record the state that an observer can see when it runs."""
    container = charm._container
    service = container.get_service(SERVICE_NAME)
    environment = charm._gen_environment()
    calls.append(
        f"{phase}: service={service.current.name},"
        f" migrations={charm._database_migration.get_status().value},"
        f" marker={container.exists(MARKER_PATH)},"
        f" unit_status={type(charm.unit.status).__name__},"
        f" port={charm._workload_config.port},"
        f" app_dir={charm._workload_config.app_dir},"
        f" secret_key_in_environment={'APP_SECRET_KEY' in environment},"
        f" base_url={environment.get('APP_BASE_URL')}"
    )


class RestartEventsCharm(TestCharm):
    """Charm that records the state visible from each restart event."""

    def __init__(self, framework: ops.Framework) -> None:
        super().__init__(framework)
        self.framework.observe(self.on.pre_restart, self._on_pre_restart)
        self.framework.observe(self.on.post_restart, self._on_post_restart)

    def _on_pre_restart(self, _event: RestartEvent) -> None:
        record("pre_restart", self)
        self._container.push(MARKER_PATH, "written before the restart", make_dirs=True)

    def _on_post_restart(self, _event: RestartEvent) -> None:
        record("post_restart", self)


class LayerAmendingCharm(RestartEventsCharm):
    """Charm whose pre_restart observer amends the Pebble layer."""

    def _on_pre_restart(self, _event: RestartEvent) -> None:
        self._container.add_layer(
            "amendment",
            {"services": {SERVICE_NAME: {"override": "merge", "environment": {"AMENDED": "yes"}}}},
            combine=True,
        )

    def _on_post_restart(self, _event: RestartEvent) -> None:
        plan = self._container.get_plan()
        calls.append(
            f"post_restart: amended={plan.services[SERVICE_NAME].environment.get('AMENDED')}"
        )


class BlockedPreRestartCharm(RestartEventsCharm):
    """Charm whose pre_restart observer reports invalid relation data."""

    def _on_pre_restart(self, _event: RestartEvent) -> None:
        raise RelationDataError("the external service is not reachable", "example-db")


class InvalidConfigPreRestartCharm(RestartEventsCharm):
    """Charm whose pre_restart observer reports invalid charm configuration."""

    def _on_pre_restart(self, _event: RestartEvent) -> None:
        raise CharmConfigInvalidError("the certificate file cannot be written")


class FailedPreRestartCharm(RestartEventsCharm):
    """Charm whose pre_restart observer fails with an unexpected error."""

    def _on_pre_restart(self, _event: RestartEvent) -> None:
        raise RuntimeError("unexpected failure")


class FailedPostRestartCharm(RestartEventsCharm):
    """Charm whose post_restart observer fails with an unexpected error."""

    def _on_post_restart(self, _event: RestartEvent) -> None:
        record("post_restart", self)
        raise RuntimeError("unexpected failure")


class WaitingPostRestartCharm(RestartEventsCharm):
    """Charm whose post_restart observer sets the unit and application status."""

    def _on_post_restart(self, _event: RestartEvent) -> None:
        record("post_restart", self)
        self.update_app_and_unit_status(ops.WaitingStatus("Waiting for the application to answer"))


class UnitOnlyStatusPostRestartCharm(RestartEventsCharm):
    """Charm whose post_restart observer sets only the unit status."""

    def _on_post_restart(self, _event: RestartEvent) -> None:
        self.unit.status = ops.BlockedStatus("application bootstrap failed")


class DeferringCharm(RestartEventsCharm):
    """Charm whose post_restart observer tries to defer the event."""

    def _on_post_restart(self, event: RestartEvent) -> None:
        event.defer()


class LibraryEvents(ops.CharmEvents):
    """Events of a charm library, as a charm that replaces ``on`` would use."""

    something_happened = ops.EventSource(ops.EventBase)


class ExtendedEventsCharm(RestartEventsCharm):
    """Charm that replaces ``on`` with the events of a library."""

    on = LibraryEvents()

    def __init__(self, framework: ops.Framework) -> None:
        super().__init__(framework)
        self.framework.observe(self.on.something_happened, self._on_something_happened)

    def _on_something_happened(self, _event: ops.EventBase) -> None:
        calls.append("something_happened")


class LayerAddingApp(App):
    """App subclass that overrides restart() with the signature used before the events.

    It adds a health check, like kernel-sec-v2 does.
    """

    def restart(self) -> None:
        self._container.add_layer(
            "extra",
            {"checks": {"alive": {"override": "replace", "tcp": {"port": 8080}}}},
            combine=True,
        )
        super().restart()


class AppSubclassCharm(RestartEventsCharm):
    """Charm whose App subclass overrides restart()."""

    def _create_app(self) -> App:
        return LayerAddingApp(
            container=self._container,
            charm_state=self._create_charm_state(),
            workload_config=self._workload_config,
            database_migration=self._database_migration,
        )


class ExternalServiceError(RelationError):
    """A charm-specific relation error, as a relation author would define it."""


class WorkloadNotReadyError(RestartBlockedError):
    """A charm-specific error for a condition that clears by itself."""

    status_class = ops.WaitingStatus


class ActiveStatusError(RestartBlockedError):
    """An error that asks for a status the framework does not accept."""

    status_class = ops.ActiveStatus


class RelationErrorPreRestartCharm(RestartEventsCharm):
    """Charm whose pre_restart observer raises a subclass of RelationError."""

    def _on_pre_restart(self, _event: RestartEvent) -> None:
        if failing["active"]:
            raise ExternalServiceError("the external service is not reachable", "example-db")
        super()._on_pre_restart(_event)


class WaitingErrorPreRestartCharm(RestartEventsCharm):
    """Charm whose pre_restart observer raises a waiting RestartBlockedError until it clears."""

    def _on_pre_restart(self, _event: RestartEvent) -> None:
        if failing["active"]:
            raise WorkloadNotReadyError("waiting for the workload files")
        super()._on_pre_restart(_event)


class RestartHookErrorPostRestartCharm(RestartEventsCharm):
    """Charm whose post_restart observer raises RestartBlockedError."""

    def _on_post_restart(self, _event: RestartEvent) -> None:
        raise RestartBlockedError("the application bootstrap failed")


class ActiveStatusErrorCharm(RestartEventsCharm):
    """Charm whose post_restart observer raises an error asking for ActiveStatus."""

    def _on_post_restart(self, _event: RestartEvent) -> None:
        raise ActiveStatusError("this must not look active")


class BootstrapFailedError(RestartFailedError):
    """A charm-specific error that fails the hook."""


class RestartFailedPostRestartCharm(RestartEventsCharm):
    """Charm whose post_restart observer raises a subclass of RestartFailedError."""

    def _on_post_restart(self, _event: RestartEvent) -> None:
        raise BootstrapFailedError("the application bootstrap must be retried")
