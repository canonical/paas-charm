# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Provide the OpenFGA relation for the custom relations framework."""

import logging

from charmlibs.interfaces.openfga import OpenfgaProviderAppData, OpenFGARequires

from paas_charm import env_templates
from paas_charm.exceptions import InvalidRelationInterfaceError, RelationDataError
from paas_charm.relations import CustomRelation, OnChange

logger = logging.getLogger(__name__)

OPENFGA_RELATION_NAME = "openfga"


class OpenfgaRelation(CustomRelation):
    """OpenFGA relation.

    Attrs:
        relation_name: Name of the relation.
    """

    relation_name = OPENFGA_RELATION_NAME

    def setup(self, on_change: OnChange) -> None:
        """Wire OpenFGA store events.

        Args:
            on_change: callback requesting a reconcile/``restart``.

        Raises:
            InvalidRelationInterfaceError: If the built-in OpenFGA relation uses an invalid
                interface.
        """
        requires = self.charm.framework.meta.requires
        if requires[OPENFGA_RELATION_NAME].interface_name != "openfga":
            raise InvalidRelationInterfaceError(
                "Built-in OpenFGA relation interface is not 'openfga'"
            )

        self._requirer = OpenFGARequires(self.charm, self.context.app_name)
        self._framework_observe(self._requirer.on.openfga_store_created, on_change)

    def ensure_ready(self) -> None:
        """Check that configured OpenFGA relation data is ready.

        Raises:
            RelationDataError: If configured OpenFGA relation data is absent.
        """
        if not self._requirer:  # not configured
            return
        if self._requirer.get_store_info() is None:
            raise RelationDataError("OpenFGA relation data is not ready", self.relation_name)

    def get_relation_data(self) -> OpenfgaProviderAppData | None:
        """Get the OpenFGA store information.

        Returns:
            The OpenFGA store information, or None if not configured or not available.
        """
        if not self._requirer:
            return None
        return self._requirer.get_store_info()

    def gen_environment(self) -> dict[str, str]:
        """Return workload environment variables for this relation.

        Returns:
            A mapping of environment variable names to values (default ``{}``).
        """
        return self._generate_openfga_env(self.get_relation_data())

    def template_fields(self) -> dict[str, str]:
        """Return the values exposed to ``env`` templates in ``paas-config.yaml``.

        Returns:
            The OpenFGA relation data fields.
        """
        return env_templates.model_fields(self.get_relation_data())

    @staticmethod
    def _generate_openfga_env(
        relation_data: OpenfgaProviderAppData | None = None,
    ) -> dict[str, str]:
        """Generate environment variables from OpenFGA relation data.

        Args:
            relation_data: The charm OpenFGA integration relation data.

        Returns:
            OpenFGA environment mappings if OpenFGA relation data is available, empty
            dictionary otherwise.
        """
        if not relation_data:
            return {}
        return {
            k: v
            for k, v in (
                ("FGA_STORE_ID", relation_data.store_id),
                ("FGA_TOKEN", relation_data.token),
                ("FGA_GRPC_API_URL", relation_data.grpc_api_url),
                ("FGA_HTTP_API_URL", relation_data.http_api_url),
            )
            if v is not None
        }
