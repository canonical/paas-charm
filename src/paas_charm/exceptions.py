# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Exceptions used by charms."""

import ops


class CharmConfigInvalidError(Exception):
    """Exception raised when a charm configuration is found to be invalid.

    Attrs:
        msg (str): Explanation of the error.
    """

    def __init__(self, msg: str):
        """Initialize a new instance of the CharmConfigInvalidError exception.

        Args:
            msg (str): Explanation of the error.
        """
        self.msg = msg


class PaasConfigError(Exception):
    """Exception raised when paas-config.yaml is invalid.

    This indicates a charm development error, not a runtime configuration issue.
    The paas-config.yaml file is part of the charm code, not operator-provided config.
    The charm developer must fix the file and redeploy the charm.
    """


class PebbleNotReadyError(Exception):
    """Exception raised when accessing pebble while it isn't ready."""


class MissingCharmLibraryError(Exception):
    """Raised when a required charm library is missing."""


class RelationError(Exception):
    """Base class for errors about a relation.

    Observers of the ``pre_restart`` and ``post_restart`` events raise it, or a subclass of
    it, to stop the restart of the workload because of a relation. The framework sets the
    unit status to ``status_class`` with the message ``"<relation>: <message>"``, and tries
    the restart again at the next ``update-status`` event. Charms and relations are
    encouraged to subclass it for their own errors.

    Attrs:
        relation: The name of the relation with error.
        status_class: The status the unit is set to. A subclass can set
            ``ops.WaitingStatus`` when the problem is expected to clear by itself.
    """

    relation: str | None = None
    status_class: type[ops.StatusBase] = ops.BlockedStatus

    def __init__(self, message: str, relation: str | None = None):
        """Initialize a new instance of the error.

        Args:
            message: Explanation of the error.
            relation: The name of the relation with error.

        Raises:
            ValueError: If relation is not provided or defined on the class.
        """
        self.relation = relation or getattr(self, "relation", None)
        if not self.relation:
            raise ValueError(f"{self.__class__.__name__} requires a 'relation' to be set.")
        super().__init__(message)


class RelationDataError(RelationError):
    """Raised when relation data is either unavailable, invalid or not usable."""


class InvalidRelationDataError(RelationDataError):
    """Raised when a relation data is invalid."""


class RestartHookError(Exception):
    """Base class for the errors raised by observers of the restart events.

    Do not raise it directly. Raise a subclass of :class:`RestartBlockedError` or of
    :class:`RestartFailedError`, depending on how the unit must react.
    """


class RestartBlockedError(RestartHookError):
    """Raised by an observer of the restart events to stop the restart and block the unit.

    Use it for a problem that is not about one relation, such as the application or the
    charm configuration. The framework sets the unit status to ``status_class`` with the
    message of the error, and tries the restart again at the next ``update-status`` event.
    Charms are encouraged to subclass it for their own errors.

    Attrs:
        status_class: The status the unit is set to. A subclass can set
            ``ops.WaitingStatus`` when the problem is expected to clear by itself.
    """

    status_class: type[ops.StatusBase] = ops.BlockedStatus


class RestartFailedError(RestartHookError):
    """Raised by an observer of the restart events to fail the hook.

    The framework logs the error and lets it fail the hook, so Juju puts the unit in error
    state and retries the hook. ``ops`` keeps nothing of the failed hook, so the retried hook
    runs the restart from the beginning. Use it for a problem that a retry can solve and that
    must not be hidden behind a status. Charms are encouraged to subclass it for their own
    errors.
    """


class InvalidCustomCOSDirectoryError(Exception):
    """Raised when the custom COS directory is invalid."""


class CustomRelationError(Exception):
    """Raised when a custom relation class is invalid.

    Raised when an entry in ``custom_relations`` is not a ``CustomRelation``
    subclass, or when the relation class is not declared in the charm metadata
    (unused custom relation).
    """


class InvalidRelationInterfaceError(Exception):
    """Raised when the relation interface is invalid."""
