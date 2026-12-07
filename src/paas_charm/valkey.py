# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Provide a wrapper around the valkey_client interface."""

import logging

import ops
from dpcharmlibs.interfaces import (
    RequirerCommonModel,
    ResourceRequirerEventHandler,
    ValkeyResponseModel,
)
from pydantic import ValidationError

from paas_charm import env_templates
from paas_charm.exceptions import (
    InvalidRelationDataError,
    InvalidRelationInterfaceError,
    RelationDataError,
)
from paas_charm.relation_fields import database_fields, url_userinfo
from paas_charm.relations import CustomRelation, OnChange
from paas_charm.utils import build_validation_error_message

logger = logging.getLogger(__name__)

VALKEY_RELATION_NAME = "valkey"


class InvalidValkeyRelationDataError(InvalidRelationDataError):
    """Represents an error with invalid Valkey relation data.

    Attributes:
        relation: The valkey relation name.
    """

    relation = VALKEY_RELATION_NAME


class ValkeyTLSNotSupportedError(InvalidRelationDataError):
    """Raised when Valkey TLS mode is enabled but not yet supported.

    Attributes:
        relation: The valkey relation name.
    """

    relation = VALKEY_RELATION_NAME


class ValkeyMultipleRelationsNotSupportedError(InvalidRelationDataError):
    """Raised when multiple Valkey relations are detected but not yet supported.

    Attributes:
        relation: The valkey relation name.
    """

    relation = VALKEY_RELATION_NAME


class ValkeyClientRequirer:  # pylint: disable=too-few-public-methods
    """Wrapper around ResourceRequirerEventHandler for Valkey."""

    def __init__(
        self,
        charm: ops.CharmBase,
        relation_name: str = VALKEY_RELATION_NAME,
    ) -> None:
        """Initialize the Valkey requirer.

        Args:
            charm: The charm instance.
            relation_name: The name of the relation.
        """
        self.valkey_interface = ResourceRequirerEventHandler(
            charm,
            relation_name,
            [RequirerCommonModel(resource="*")],
            response_model=ValkeyResponseModel,
        )

    def to_relation_data(self) -> ValkeyResponseModel | None:
        """Get Valkey relation data object.

        The dpcharmlibs build_model resolves secret fields (username, password)
        automatically via model validators when the repository context is provided.

        Raises:
            InvalidValkeyRelationDataError: If invalid Valkey connection parameters were provided.
            ValkeyMultipleRelationsNotSupportedError: If more than one valkey relation exists.
            ValkeyTLSNotSupportedError: If the Valkey relation has TLS enabled.

        Returns:
            ValkeyResponseModel with resolved secrets, or None if not ready.
        """
        relations = self.valkey_interface.relations
        if not relations:
            return None
        if len(relations) > 1:
            raise ValkeyMultipleRelationsNotSupportedError(
                "Multiple valkey relations are not supported"
            )
        try:
            relation = relations[0]
            model = self.valkey_interface.interface.build_model(
                relation.id, component=relation.app
            )
        except ValidationError as exc:
            error_messages = build_validation_error_message(exc, underscore_to_dash=True)
            logger.error(error_messages.long)
            raise InvalidValkeyRelationDataError(
                f"Invalid ValkeyResponseModel: {error_messages.short}"
            ) from exc

        if not model.requests:
            return None
        response = model.requests[0]
        if response.tls:
            raise ValkeyTLSNotSupportedError("TLS mode is not supported for Valkey")
        return response


class ValkeyRelation(CustomRelation):
    """Valkey key-value store relation.

    Attrs:
        relation_name: Name of the relation.
    """

    relation_name = VALKEY_RELATION_NAME

    def setup(self, on_change: OnChange) -> None:
        """Wire Valkey relation events.

        Args:
            on_change: callback requesting a reconcile/``restart``.

        Raises:
            InvalidRelationInterfaceError: If the built-in Valkey relation uses an invalid
                interface.
        """
        requires = self.charm.framework.meta.requires
        if requires["valkey"].interface_name != "valkey_client":
            raise InvalidRelationInterfaceError(
                "Built-in Valkey relation interface is not 'valkey_client'"
            )

        self._requirer = ValkeyClientRequirer(
            charm=self.charm, relation_name=ValkeyRelation.relation_name
        )
        valkey_events = self._requirer.valkey_interface.on
        self._framework_observe(valkey_events.resource_created, on_change, rerun_migrations=True)
        self._framework_observe(valkey_events.endpoints_changed, on_change, rerun_migrations=True)
        self._framework_observe(
            valkey_events.read_only_endpoints_changed, on_change, rerun_migrations=False
        )
        self._framework_observe(
            valkey_events.authentication_updated, on_change, rerun_migrations=False
        )
        self._framework_observe(
            self.charm.on[self.relation_name].relation_broken,
            on_change,
            rerun_migrations=False,
        )

    def ensure_ready(self) -> None:
        """Check that configured Valkey relation data is ready.

        Raises:
            RelationDataError: If configured Valkey relation data is absent, invalid,
                or unsupported.
        """
        if not self._requirer:  # not configured
            return
        try:
            relation_data = self._requirer.to_relation_data()
        except RelationDataError as exc:
            raise RelationDataError(str(exc), self.relation_name) from exc
        if relation_data is None:
            raise RelationDataError("Valkey relation data is not ready", self.relation_name)

    def get_relation_data(self) -> ValkeyResponseModel | None:
        """Get the Valkey relation data.

        Returns:
            The Valkey relation data, or None if not configured or not available.
        """
        if not self._requirer:
            return None
        return self._requirer.to_relation_data()

    def gen_environment(self) -> dict[str, str]:
        """Return workload environment variables for this relation.

        Returns:
            A mapping of environment variable names to values (default ``{}``).
        """
        return self._generate_valkey_env(self.get_relation_data())

    def template_fields(self) -> dict[str, str]:
        """Return the values exposed to ``env`` templates in ``paas-config.yaml``.

        Returns:
            The Valkey relation data fields and the parts of the connection URL.
        """
        relation_data = self.get_relation_data()
        if relation_data is None:
            return {}
        return {
            **env_templates.model_fields(relation_data),
            **_valkey_connection_fields(relation_data),
        }

    @staticmethod
    def _generate_valkey_env(
        relation_data: ValkeyResponseModel | None = None,
    ) -> dict[str, str]:
        """Generate environment variables from Valkey relation data.

        Args:
            relation_data: The ValkeyResponseModel from dpcharmlibs with resolved secrets.

        Returns:
            Valkey environment mappings if Valkey relation data is available, empty
            dictionary otherwise.
        """
        if not relation_data:
            return {}
        return {
            **{
                f"VALKEY_DB_{k.upper()}": v
                for k, v in _valkey_connection_fields(relation_data).items()
            },
            "VALKEY_DB_READ_ONLY_ENDPOINTS": relation_data.read_only_endpoints or "",
            "VALKEY_DB_SENTINEL_ENDPOINTS": relation_data.sentinel_endpoints or "",
            "VALKEY_MODE": relation_data.mode or "",
            "VALKEY_VERSION": relation_data.version or "",
        }


def _valkey_connection_fields(relation_data: ValkeyResponseModel) -> dict[str, str]:
    """Build the connection URL and raw component fields for all frameworks.

    Args:
        relation_data: Valkey connection details with resolved credentials.

    Returns:
        Connection fields with encoded credentials in URLs only.
    """
    endpoint = str(relation_data.endpoints)
    scheme, separator, address = endpoint.partition("://")
    if not separator:
        scheme, address = "valkey", endpoint
    user_info = url_userinfo(relation_data.username, relation_data.password)
    parts = database_fields(f"{scheme}://{user_info}{address}")
    for key in ("username", "password"):
        value = getattr(relation_data, key)
        if value is None:
            parts.pop(key, None)
        else:
            parts[key] = value
    return parts
