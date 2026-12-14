# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Provide the built-in relation for the opensearch_client interface."""

import logging
import pathlib

import ops
from charms.data_platform_libs.v0.data_interfaces import OpenSearchRequires
from pydantic import BaseModel, Field, ValidationError

from paas_charm.exceptions import (
    InvalidRelationInterfaceError,
    PaasConfigError,
    RelationDataError,
)
from paas_charm.paas_config import CONFIG_FILE_NAME, OpenSearchConfig, read_paas_config
from paas_charm.relations import CustomRelation, OnChange
from paas_charm.utils import build_validation_error_message

logger = logging.getLogger(__name__)

OPENSEARCH_RELATION_NAME = "opensearch"
OPENSEARCH_INDEX_PLACEHOLDER = "placeholder"
OPENSEARCH_TLS_CA_PATH = pathlib.Path("/tmp/paas-charm/opensearch-ca.pem")  # nosec: B108


class PaaSOpenSearchRelationData(BaseModel):
    """Connection details shared by the OpenSearch provider.

    Attributes:
        endpoints: Comma-separated list of ``host:port`` addresses of the OpenSearch nodes.
        username: Username of the user that the provider created for the relation.
        password: Password of the user that the provider created for the relation.
        index: Index that the provider created for the relation.
        version: OpenSearch version.
        tls_ca: PEM-encoded CA chain of the OpenSearch certificates.
    """

    endpoints: str
    username: str
    password: str
    tls_ca: str = Field(alias="tls-ca")
    index: str | None = None
    version: str | None = None


class OpenSearchRelation(CustomRelation):
    """The built-in opensearch relation, configured in paas-config.yaml.

    Attrs:
        relation_name: Name of the relation.
    """

    relation_name = OPENSEARCH_RELATION_NAME

    def setup(self, on_change: OnChange) -> None:
        """Create the OpenSearch requirer and wire its events to ``on_change``.

        Args:
            on_change: callback requesting a reconcile/``restart``.

        Raises:
            InvalidRelationInterfaceError: If the built-in OpenSearch relation uses an invalid
                interface.
            PaasConfigError: If paas-config.yaml has no opensearch section.
        """
        requires = self.charm.framework.meta.requires
        if requires[OPENSEARCH_RELATION_NAME].interface_name != "opensearch_client":
            raise InvalidRelationInterfaceError(
                "Built-in OpenSearch relation interface is not 'opensearch_client'"
            )
        relation_interfaces = {
            endpoint: meta.interface_name for endpoint, meta in requires.items()
        }
        config = read_paas_config(relation_interfaces).get_relation_config(
            OPENSEARCH_RELATION_NAME, OpenSearchConfig
        )
        if config is None:
            raise PaasConfigError(
                f"{CONFIG_FILE_NAME} has no opensearch section, which the "
                f"{OPENSEARCH_RELATION_NAME} relation requires"
            )

        self._requirer = OpenSearchRequires(
            self.charm,
            OPENSEARCH_RELATION_NAME,
            f"{self.context.app_name}_{OPENSEARCH_INDEX_PLACEHOLDER}",
            extra_user_roles=config.extra_user_roles,
        )
        self._framework_observe(self._requirer.on.index_created, on_change, True)
        # OpenSearchRequires emits no event when the provider shares the CA after the
        # credentials and the endpoints, so reconcile on every relation-changed event.
        for event in (
            self._requirer.on.authentication_updated,
            self.charm.on[OPENSEARCH_RELATION_NAME].relation_changed,
            self.charm.on[OPENSEARCH_RELATION_NAME].relation_broken,
        ):
            self._framework_observe(event, on_change)

    def ensure_ready(self) -> None:
        """Check that the provider has shared the OpenSearch connection details.

        Raises:
            RelationDataError: If there is more than one opensearch relation, or if the
                connection details are missing, incomplete or unreadable.
        """
        if self._relation_data() is None:
            raise RelationDataError("OpenSearch relation data is not ready", self.relation_name)

    def gen_environment(self) -> dict[str, str]:
        """Return workload environment variables for this relation and sync the CA file.

        Returns:
            A mapping of environment variable names to values.
        """
        relation_data = self._relation_data()
        # pylint: disable-next=fixme
        # TODO: This needs to be moved into side effect hooks when they are implemented.
        self._sync_tls_ca_file(relation_data.tls_ca if relation_data else None)
        return self._generate_opensearch_env(relation_data)

    def _sync_tls_ca_file(self, tls_ca: str | None) -> None:
        """Write the CA chain to the workload container, or remove it when there is none.

        Args:
            tls_ca: The PEM-encoded CA chain shared by the provider.
        """
        container = self.charm.unit.get_container(self.context.container_name)
        try:
            if tls_ca:
                container.push(OPENSEARCH_TLS_CA_PATH, tls_ca, make_dirs=True)
            elif container.exists(OPENSEARCH_TLS_CA_PATH):
                container.remove_path(OPENSEARCH_TLS_CA_PATH)
        except (ops.pebble.ConnectionError, ops.pebble.PathError):
            logger.warning("Cannot sync the OpenSearch CA file", exc_info=True)

    def _relation_data(self) -> PaaSOpenSearchRelationData | None:
        """Return the provider's connection details, or None until it has shared them.

        Raises:
            RelationDataError: If there is more than one opensearch relation, or if the
                relation secrets can't be read.

        Returns:
            The provider's connection details, or None until it has shared them.
        """
        if not self._requirer:
            return None
        relations = self._requirer.relations
        if len(relations) > 1:
            raise RelationDataError(
                "Multiple OpenSearch relations are not supported", self.relation_name
            )
        if not relations:
            return None
        try:
            databag = self._requirer.fetch_relation_data(
                fields=["endpoints", "username", "password", "tls-ca", "index", "version"]
            ).get(relations[0].id, {})
        except ops.ModelError as exc:
            logger.error("Cannot read the OpenSearch relation secrets: %s", exc)
            raise RelationDataError(
                "Cannot read the OpenSearch relation secrets", self.relation_name
            ) from exc
        try:
            return PaaSOpenSearchRelationData.model_validate(databag)
        except ValidationError as exc:
            error_messages = build_validation_error_message(exc, underscore_to_dash=True)
            logger.info("OpenSearch relation data is not ready: %s", error_messages.long)
            return None

    @staticmethod
    def _generate_opensearch_env(
        relation_data: PaaSOpenSearchRelationData | None,
    ) -> dict[str, str]:
        """Return the OPENSEARCH_* variables.

        Args:
            relation_data: The provider's connection details.

        Returns:
            A mapping of environment variable names to values, without the fields that the
            provider hasn't shared.
        """
        if not relation_data:
            return {}
        return {
            k: v
            for k, v in (
                ("OPENSEARCH_ENDPOINTS", relation_data.endpoints),
                ("OPENSEARCH_USERNAME", relation_data.username),
                ("OPENSEARCH_PASSWORD", relation_data.password),
                ("OPENSEARCH_INDEX", relation_data.index),
                ("OPENSEARCH_VERSION", relation_data.version),
                ("OPENSEARCH_TLS_CA", relation_data.tls_ca),
                ("OPENSEARCH_TLS_CA_FILE", str(OPENSEARCH_TLS_CA_PATH)),
            )
            if v is not None
        }
