# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Provide a wrapper around http-proxy integration lib."""

from dataclasses import asdict, fields

from charms.squid_forward_proxy.v0.http_proxy import (
    HttpProxyRequirer,
    HTTPProxyUnavailableError,
    ProxyConfig,
)

from paas_charm.exceptions import InvalidRelationInterfaceError, RelationDataError
from paas_charm.relations import CustomRelation, OnChange

HTTP_PROXY_RELATION_NAME = "http-proxy"


class HttpProxyRelationDataError(RelationDataError):
    """Raised when http-proxy relation data is either unavailable, invalid or not ready.

    Attributes:
        relation: The http-proxy relation name.
    """

    relation = HTTP_PROXY_RELATION_NAME


class PaaSHttpProxyRequirer(HttpProxyRequirer):
    """Wrapper around HttpProxyRequirer."""

    def fetch_proxies(self) -> ProxyConfig:
        """Get HTTP proxy values returned by the provider.

        Returns:
            HTTP proxy values.

        Raises:
            HttpProxyRelationDataError: If http-proxy relation data is either unavailable,
            invalid or not usable.
        """
        try:
            return super().fetch_proxies()
        except HTTPProxyUnavailableError as exc:
            raise HttpProxyRelationDataError(
                f"HTTP proxy relation data is unavailable: {exc}"
            ) from exc


def http_proxy_template_fields() -> set[str]:
    """Get the http-proxy field names exposed to ``env`` templates.

    Returns:
        The proxy configuration fields.
    """
    return {field.name for field in fields(ProxyConfig)}


class HttpProxyRelation(CustomRelation):
    """HTTP proxy relation.

    Attrs:
        relation_name: Name of the relation.
    """

    relation_name = HTTP_PROXY_RELATION_NAME

    def setup(self, on_change: OnChange) -> None:
        """Wire http-proxy relation events.

        Args:
            on_change: callback requesting a reconcile/``restart``.

        Raises:
            InvalidRelationInterfaceError: If the built-in http-proxy relation uses an
                invalid interface.
        """
        requires = self.charm.framework.meta.requires
        if requires[HTTP_PROXY_RELATION_NAME].interface_name != "http_proxy":
            raise InvalidRelationInterfaceError(
                "Built-in http-proxy relation interface is not 'http_proxy'"
            )

        self._requirer = PaaSHttpProxyRequirer(self.charm)
        self._framework_observe(
            self.charm.on[HTTP_PROXY_RELATION_NAME].relation_changed, on_change
        )
        self._framework_observe(self.charm.on[HTTP_PROXY_RELATION_NAME].relation_broken, on_change)

    def ensure_ready(self) -> None:
        """Check that configured http-proxy relation data is ready.

        Raises:
            RelationDataError: If configured http-proxy relation data is absent or invalid.
        """
        if not self._requirer:  # not configured
            return
        try:
            self._requirer.fetch_proxies()
        except HttpProxyRelationDataError as exc:
            raise RelationDataError(str(exc), self.relation_name) from exc

    def get_relation_data(self) -> ProxyConfig | None:
        """Get the http-proxy relation data.

        Returns:
            The proxy configuration, or None if not configured, not related or not
            available.
        """
        if not self._requirer:
            return None
        relation = self.charm.model.get_relation(self.relation_name)
        # A broken relation still has its provider data during the relation-broken
        # event, but the workload must not keep the proxy environment variables.
        if relation is None or not relation.active:
            return None
        try:
            return self._requirer.fetch_proxies()
        except HttpProxyRelationDataError:
            return None

    def gen_environment(self) -> dict[str, str]:
        """Return workload environment variables for this relation.

        Returns:
            A mapping of environment variable names to values (default ``{}``).
        """
        return self._generate_http_proxy_env(self.get_relation_data())

    def template_fields(self) -> dict[str, str]:
        """Return the values exposed to ``env`` templates in ``paas-config.yaml``.

        Returns:
            The http-proxy relation data fields.
        """
        relation_data = self.get_relation_data()
        return asdict(relation_data) if relation_data else {}

    @staticmethod
    def _generate_http_proxy_env(relation_data: ProxyConfig | None = None) -> dict[str, str]:
        """Generate environment variables from http-proxy relation data.

        Proxy values are exported in both lower and upper case, matching the
        Juju-wide proxy environment variables.

        Args:
            relation_data: The charm http-proxy integration relation data.

        Returns:
            Proxy environment mappings if relation data is available, empty dictionary
            otherwise.
        """
        if not relation_data:
            return {}
        env: dict[str, str] = {}
        for name in ("http_proxy", "https_proxy"):
            value = getattr(relation_data, name)
            if value:
                env[name] = str(value)
                env[name.upper()] = str(value)
        return env
