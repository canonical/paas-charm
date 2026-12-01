# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for interface-dispatched relation configuration in paas_config."""

import typing

import pytest
import yaml
from pydantic import Field

from paas_charm.exceptions import PaasConfigError
from paas_charm.paas_config import (
    CONFIG_FILE_NAME,
    RELATION_CONFIG_BY_INTERFACE,
    IngressRelationConfig,
    OAuthRelationConfig,
    PaasConfig,
    RelationConfig,
    read_paas_config,
)


class _DummyOpenSearchRelationConfig(RelationConfig):
    """Test RelationConfig subclass with a required field."""

    extra_user_roles: typing.Literal["admin"] = Field(alias="extra-user-roles")


class TestRelationConfigDispatch:
    """Tests for interface-dispatched relation configuration validation."""

    def test_multiple_oauth_and_optional_other_relation(self, tmp_path, monkeypatch):
        """
        arrange: register an opensearch_client RelationConfig subclass and write a
            paas-config.yaml with two oauth endpoints and one opensearch endpoint.
        act: read the config with relation_interfaces mapping each endpoint to its interface.
        assert: each endpoint is parsed into its interface-specific RelationConfig subclass and
            missing endpoints return None.
        """
        monkeypatch.setitem(
            RELATION_CONFIG_BY_INTERFACE, "opensearch_client", _DummyOpenSearchRelationConfig
        )
        (tmp_path / CONFIG_FILE_NAME).write_text(
            yaml.safe_dump(
                {
                    "relations": {
                        "user-oauth": {"redirect-path": "/user/cb"},
                        "admin-oauth": {"redirect-path": "/admin/cb", "scopes": ["openid"]},
                        "opensearch": {"extra-user-roles": "admin"},
                    }
                }
            ),
            encoding="utf-8",
        )
        config = read_paas_config(
            {
                "user-oauth": "oauth",
                "admin-oauth": "oauth",
                "opensearch": "opensearch_client",
            },
            tmp_path,
        )
        assert config.get_relation_config("user-oauth", OAuthRelationConfig) == (
            OAuthRelationConfig(redirect_path="/user/cb")
        )
        assert config.get_relation_config("admin-oauth", OAuthRelationConfig) == (
            OAuthRelationConfig(redirect_path="/admin/cb", scopes=["openid"])
        )
        assert config.get_relation_config("opensearch", _DummyOpenSearchRelationConfig) == (
            _DummyOpenSearchRelationConfig(extra_user_roles="admin")
        )
        assert config.get_relation_config("missing", OAuthRelationConfig) is None

    def test_empty_required_relation_does_not_fall_back_to_oauth(self, tmp_path, monkeypatch):
        """
        arrange: register an opensearch_client RelationConfig with a required field and write an
            empty mapping for the opensearch endpoint in paas-config.yaml.
        act: read the config with opensearch mapped to opensearch_client.
        assert: PaasConfigError is raised referencing the missing required field.
        """
        monkeypatch.setitem(
            RELATION_CONFIG_BY_INTERFACE, "opensearch_client", _DummyOpenSearchRelationConfig
        )
        (tmp_path / CONFIG_FILE_NAME).write_text(
            yaml.safe_dump({"relations": {"opensearch": {}}}),
            encoding="utf-8",
        )
        with pytest.raises(PaasConfigError) as exc_info:
            read_paas_config({"opensearch": "opensearch_client"}, tmp_path)
        assert "relations.opensearch.extra-user-roles" in str(exc_info.value)

    def test_omitted_optional_relation_allowed(self, tmp_path, monkeypatch):
        """
        arrange: register an opensearch_client RelationConfig and write a paas-config.yaml that
            configures only the oidc endpoint.
        act: read the config with both oidc and opensearch declared in relation_interfaces.
        assert: oidc parses with defaults and the omitted opensearch relation returns None.
        """
        monkeypatch.setitem(
            RELATION_CONFIG_BY_INTERFACE, "opensearch_client", _DummyOpenSearchRelationConfig
        )
        (tmp_path / CONFIG_FILE_NAME).write_text(
            yaml.safe_dump({"relations": {"oidc": {}}}),
            encoding="utf-8",
        )
        config = read_paas_config(
            {"oidc": "oauth", "opensearch": "opensearch_client"},
            tmp_path,
        )
        assert config.get_relation_config("oidc", OAuthRelationConfig) == OAuthRelationConfig()
        assert config.get_relation_config("opensearch", _DummyOpenSearchRelationConfig) is None

    def test_raw_relations_without_context_rejected(self):
        """
        arrange: raw relation mapping input with no relation_interfaces validation context.
        act: validate the mapping with PaasConfig.model_validate.
        assert: PaasConfigError is raised referencing relations.oidc.
        """
        with pytest.raises(PaasConfigError) as exc_info:
            PaasConfig.model_validate({"relations": {"oidc": {}}})
        assert "relations.oidc" in str(exc_info.value)

    @pytest.mark.parametrize(
        "endpoint, diagnostic",
        [
            pytest.param("missing", "unknown endpoint 'missing'", id="unknown-endpoint"),
            pytest.param(
                "db",
                "interface 'postgresql_client' does not accept settings",
                id="unsupported-interface",
            ),
        ],
    )
    def test_unknown_endpoint_and_unsupported_interface_rejected_in_read(
        self, tmp_path, endpoint, diagnostic
    ):
        """
        arrange: write a paas-config.yaml containing an unknown endpoint or an endpoint whose
            interface does not accept relation settings.
        act: call read_paas_config with relation_interfaces declaring only db as postgresql_client.
        assert: PaasConfigError is raised with the expected diagnostic message.
        """
        (tmp_path / CONFIG_FILE_NAME).write_text(
            yaml.safe_dump({"relations": {endpoint: {}}}),
            encoding="utf-8",
        )
        with pytest.raises(PaasConfigError, match=diagnostic):
            read_paas_config({"db": "postgresql_client"}, tmp_path)

    def test_get_relation_config_type_mismatch(self):
        """
        arrange: a PaasConfig containing an OAuthRelationConfig for the oidc endpoint.
        act: request the oidc relation config with _DummyOpenSearchRelationConfig as expected type.
        assert: TypeError is raised mentioning the expected config type.
        """
        config = PaasConfig(relations={"oidc": OAuthRelationConfig()})
        with pytest.raises(TypeError, match="expected _DummyOpenSearchRelationConfig"):
            config.get_relation_config("oidc", _DummyOpenSearchRelationConfig)

    def test_incompatible_model_type_rejected(self, monkeypatch):
        """
        arrange: register an opensearch_client RelationConfig subclass.
        act: validate a PaasConfig passing a pre-built OAuthRelationConfig for the opensearch
            endpoint.
        assert: PaasConfigError is raised mentioning the expected config type.
        """
        monkeypatch.setitem(
            RELATION_CONFIG_BY_INTERFACE, "opensearch_client", _DummyOpenSearchRelationConfig
        )
        with pytest.raises(PaasConfigError, match="expected _DummyOpenSearchRelationConfig"):
            PaasConfig.model_validate(
                {"relations": {"opensearch": OAuthRelationConfig()}},
                context={"relation_interfaces": {"opensearch": "opensearch_client"}},
            )


class TestIngressRelationConfig:
    """Tests for ingress relation settings in paas-config.yaml."""

    def test_defaults(self, tmp_path):
        """Default to no port override and strip-prefix enabled."""
        (tmp_path / CONFIG_FILE_NAME).write_text(
            yaml.safe_dump({"relations": {"ingress": {}}}),
            encoding="utf-8",
        )
        config = read_paas_config({"ingress": "ingress"}, tmp_path)
        assert config.get_relation_config("ingress", IngressRelationConfig) == (
            IngressRelationConfig(port=None, strip_prefix=True)
        )

    def test_valid_multiple_ingresses(self, tmp_path):
        """Parse port and strip-prefix settings for multiple ingress endpoints."""
        (tmp_path / CONFIG_FILE_NAME).write_text(
            yaml.safe_dump(
                {
                    "relations": {
                        "ingress": {"port": 8000, "strip-prefix": True},
                        "metrics-ingress": {"port": 9102, "strip-prefix": False},
                    }
                }
            ),
            encoding="utf-8",
        )
        config = read_paas_config(
            {"ingress": "ingress", "metrics-ingress": "ingress"},
            tmp_path,
        )
        assert config.get_relation_config("ingress", IngressRelationConfig) == (
            IngressRelationConfig(port=8000, strip_prefix=True)
        )
        assert config.get_relation_config("metrics-ingress", IngressRelationConfig) == (
            IngressRelationConfig(port=9102, strip_prefix=False)
        )

    @pytest.mark.parametrize(
        "settings, diagnostic",
        [
            pytest.param({"port": 0}, "greater than 0", id="port-zero"),
            pytest.param({"port": 65536}, "less than or equal to 65535", id="port-too-high"),
            pytest.param({"port": "8080"}, "valid integer", id="port-string"),
            pytest.param({"port": True}, "valid integer", id="port-bool"),
            pytest.param({"strip-prefix": "true"}, "valid boolean", id="strip-prefix-string"),
            pytest.param({"redirect-https": True}, "Extra inputs", id="unsupported-redirect"),
            pytest.param({"scheme": "https"}, "Extra inputs", id="unsupported-scheme"),
            pytest.param(
                {"healthcheck-params": {"path": "/health"}},
                "Extra inputs",
                id="unsupported-healthcheck",
            ),
            pytest.param({"redirect-path": "/cb"}, "Extra inputs", id="oauth-key-on-ingress"),
        ],
    )
    def test_invalid(self, tmp_path, settings, diagnostic):
        """Reject invalid or unsupported ingress settings."""
        (tmp_path / CONFIG_FILE_NAME).write_text(
            yaml.safe_dump({"relations": {"metrics-ingress": settings}}),
            encoding="utf-8",
        )
        with pytest.raises(PaasConfigError) as exc_info:
            read_paas_config({"metrics-ingress": "ingress"}, tmp_path)
        assert "relations.metrics-ingress" in str(exc_info.value)
        assert diagnostic in str(exc_info.value.__cause__)
