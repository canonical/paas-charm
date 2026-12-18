# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Provide the database relation for the custom relations framework."""

import dataclasses
import logging

from charms.data_platform_libs.v0.data_interfaces import DatabaseRequires
from pydantic import BaseModel

from paas_charm import env_templates
from paas_charm.exceptions import InvalidRelationDataError, RelationDataError
from paas_charm.relation_fields import DatabaseURLFields, database_fields, db_url_to_env_variables
from paas_charm.relations import CustomRelation, OnChange

SUPPORTED_DB_INTERFACES = {
    "mysql_client": "mysql",
    "postgresql_client": "postgresql",
    "mongodb_client": "mongodb",
}

logger = logging.getLogger(__name__)


class PaaSDatabaseRelationData(BaseModel):
    """Data model for database relation data.

    Attributes:
        uris: A commat separated list of URIs for the database.
    """

    uris: str


class PaaSDatabaseRequires(DatabaseRequires):  # pylint: disable=too-many-ancestors
    """Class to handle database relations."""

    def to_relation_data(self) -> PaaSDatabaseRelationData | None:
        """Convert the current state to relation data.

        Returns:
            DatabaseRelationData: The relation data if available, None otherwise.
        """
        relation_data = list(
            self.fetch_relation_data(
                fields=["uris", "endpoints", "username", "password", "database"]
            ).values()
        )

        if not relation_data:
            return None

        # There can be only one database integrated at a time
        # with the same interface name. See: metadata.yaml
        data = relation_data[0]

        if "uris" in data:
            return PaaSDatabaseRelationData(uris=data["uris"])

        # Check that the relation data is well formed according to the following json_schema:
        # https://github.com/canonical/charm-relation-interfaces/blob/main/interfaces/mysql_client/v0/schemas/provider.json
        if not all(data.get(key) for key in ("endpoints", "username", "password")):
            logger.warning("Incorrect relation data from the data provider: %s", data)
            return None

        database_name = data.get("database", self.database)
        endpoint = data["endpoints"].split(",")[0]
        return PaaSDatabaseRelationData(
            uris=f"{self.relation_name}://"
            f"{data['username']}:{data['password']}"
            f"@{endpoint}/{database_name}"
        )


def database_template_fields() -> set[str]:
    """Get the database field names exposed to ``env`` templates.

    Returns:
        The relation data fields together with the parsed connection URL parts.
    """
    return set(PaaSDatabaseRelationData.model_fields) | {
        field.name for field in dataclasses.fields(DatabaseURLFields)
    }


class DatabaseRelation(CustomRelation):
    """PostgreSQL, MySQL or MongoDB database relation.

    The relation name and database name are set per declared endpoint by
    :func:`database_relation_classes`.

    Attrs:
        relation_name: Name of the relation.
        interface_name: Interface name declared for the endpoint in the charm metadata.
        database_name: Database name used as the environment variable prefix.
    """

    relation_name = ""
    interface_name = ""
    database_name = ""

    def setup(self, on_change: OnChange) -> None:
        """Wire database relation events.

        Args:
            on_change: callback requesting a reconcile/``restart``.
        """
        self._requirer = PaaSDatabaseRequires(
            self.charm,
            relation_name=self.relation_name,
            database_name=self.context.app_name,
        )
        # Matches the observer set used before the custom relations migration: a new
        # database or new endpoints re-run the migrations, a broken relation does not.
        # This intentionally does not observe the raw `relation_changed` event, because
        # `DatabaseRequires` emits `database_created` and `endpoints_changed` from that
        # same hook, so observing both would reconcile twice per provider update.
        self._framework_observe(
            self._requirer.on.database_created, on_change, rerun_migrations=True
        )
        self._framework_observe(
            self._requirer.on.endpoints_changed, on_change, rerun_migrations=True
        )
        self._framework_observe(
            self.charm.on[self.relation_name].relation_broken,
            on_change,
            rerun_migrations=False,
        )

    def ensure_ready(self) -> None:
        """Check that configured database relation data is ready.

        Raises:
            RelationDataError: If configured database relation data is absent or invalid.
        """
        if not self._requirer:  # not configured
            return
        try:
            relation_data = self._requirer.to_relation_data()
        except InvalidRelationDataError as exc:
            raise RelationDataError(str(exc), self.relation_name) from exc
        if relation_data is None:
            raise RelationDataError(
                f"{self.relation_name} relation data is not ready", self.relation_name
            )

    def get_relation_data(self) -> PaaSDatabaseRelationData | None:
        """Get the database relation data.

        Returns:
            The database relation data, or None if not configured or not available.
        """
        if not self._requirer:
            return None
        return self._requirer.to_relation_data()

    def gen_environment(self) -> dict[str, str]:
        """Return workload environment variables for this relation.

        Returns:
            A mapping of environment variable names to values (default ``{}``).
        """
        return self._generate_db_env(self.database_name, self.get_relation_data())

    def template_fields(self) -> dict[str, str]:
        """Return the values exposed to ``env`` templates in ``paas-config.yaml``.

        Returns:
            The database relation data fields and the parts of the connection URL.
        """
        relation_data = self.get_relation_data()
        if not relation_data:
            return {}
        return {
            **env_templates.model_fields(relation_data),
            **database_fields(relation_data.uris),
        }

    @staticmethod
    def _db_env(database_name: str, relation_data: PaaSDatabaseRelationData) -> dict[str, str]:
        """Generate the environment variables shared by every framework.

        Args:
            database_name: The name of the database, i.e. POSTGRESQL.
            relation_data: The charm database integration relation data.

        Returns:
            The database environment mappings with the ``<NAME>_DB_`` prefix.
        """
        return db_url_to_env_variables(database_name.upper(), relation_data.uris)

    @classmethod
    def _generate_db_env(
        cls, database_name: str, relation_data: PaaSDatabaseRelationData | None = None
    ) -> dict[str, str]:
        """Generate environment variable from database relation data.

        Args:
            database_name: The name of the database, i.e. POSTGRESQL.
            relation_data: The charm database integration relation data.

        Returns:
            Database environment mappings if DatabaseRelationData is available, empty
            dictionary otherwise.
        """
        if not relation_data:
            return {}
        return cls._db_env(database_name, relation_data)


def database_relation_classes(
    interfaces: dict[str, str | None],
    base_class: type[CustomRelation] | None = None,
) -> list[type[CustomRelation]]:
    """Build a built-in database relation class for each declared database endpoint.

    Only endpoints named after the database type are handled: ``postgresql`` with the
    ``postgresql_client`` interface, ``mysql`` with ``mysql_client`` and ``mongodb`` with
    ``mongodb_client``. The endpoint name is used as the connection URL scheme, so an
    endpoint declared with a supported database interface under another name, for
    example ``main-db``, is logged as a warning and not handled. Endpoints declared with
    any other interface are silently ignored, as before: an endpoint named after a
    database but declared with a non-database interface is not a database relation.

    Args:
        interfaces: Declared endpoints mapped to their Juju interface names.
        base_class: Database relation class to derive the endpoint classes from, so that
            frameworks can specialise the environment generation. Defaults to
            :class:`DatabaseRelation`.

    Returns:
        One database relation class per endpoint named after the database type of its
        supported database interface.
    """
    base_class = base_class or DatabaseRelation
    classes: list[type[CustomRelation]] = []
    for endpoint, interface_name in interfaces.items():
        database_name = SUPPORTED_DB_INTERFACES.get(interface_name or "")
        if database_name is None:
            continue
        if endpoint != database_name:
            logger.warning(
                "Endpoint %r uses the %r interface but is not named %r, so paas-charm does "
                "not handle it. Name the endpoint %r to have the charm manage this database "
                "relation.",
                endpoint,
                interface_name,
                database_name,
                database_name,
            )
            continue
        attributes = {
            "relation_name": endpoint,
            "interface_name": interface_name,
            "database_name": database_name,
            "__doc__": (
                f"{database_name.capitalize()} database relation declared as the "
                f"{endpoint!r} endpoint."
            ),
        }
        classes.append(type(base_class.__name__, (base_class,), attributes))
    return classes
