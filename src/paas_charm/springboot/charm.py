# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Spring Boot Charm service."""

import logging
import pathlib
import typing
from urllib.parse import urlparse

import ops
from dpcharmlibs.interfaces import ValkeyResponseModel
from pydantic import ConfigDict, Field

from paas_charm.app import App, WorkloadConfig
from paas_charm.app import generate_db_env as base_generate_db_env
from paas_charm.charm import PaasCharm, RestartEvent
from paas_charm.framework import FrameworkConfig
from paas_charm.http_proxy import HttpProxyRelation
from paas_charm.openfga import OpenfgaRelation
from paas_charm.opensearch import OpenSearchRelation, PaaSOpenSearchRelationData
from paas_charm.rabbitmq import RabbitMQRelation
from paas_charm.relations import OnChange
from paas_charm.s3 import S3Relation
from paas_charm.saml import SamlRelation
from paas_charm.smtp import SmtpRelation
from paas_charm.tracing import TracingRelation
from paas_charm.valkey import ValkeyRelation

if typing.TYPE_CHECKING:
    from charmlibs.interfaces.openfga import OpenfgaProviderAppData
    from charmlibs.interfaces.smtp import SmtpRelationData

    from paas_charm.databases import PaaSDatabaseRelationData
    from paas_charm.oauth import PaaSOAuthRelationData
    from paas_charm.paas_config import OAuthRelationConfig
    from paas_charm.rabbitmq import PaaSRabbitMQRelationData
    from paas_charm.s3 import PaaSS3RelationData
    from paas_charm.saml import PaaSSAMLRelationData
    from paas_charm.tracing import PaaSTracingRelationData

logger = logging.getLogger(__name__)

WORKLOAD_CONTAINER_NAME = "app"


class SpringBootConfig(FrameworkConfig):
    """Represent Spring Boot builtin configuration values.

    Attrs:
        server_port: port where the application is listening
        app_profiles: active profiles for the Spring Boot app
        secret_key: a secret key that will be used for securely signing the session cookie
            and can be used for any other security related needs by your Flask application.
        model_config: Pydantic model configuration.
    """

    server_port: int = Field(default=8080, gt=0)
    app_profiles: str | None = Field(alias="app-profiles", default=None, min_length=1)
    secret_key: str | None = Field(alias="app-secret-key", default=None, min_length=1)

    model_config = ConfigDict(extra="ignore")


def generate_prometheus_env(workload_config: WorkloadConfig) -> dict[str, str]:
    """Generate environment variable from WorkloadConfig.

    Args:
        workload_config: The charm workload config.

    Returns:
        Default Prometheus environment mappings.
    """
    if not workload_config.metrics_path:
        return {"management.endpoints.web.exposure.include": "prometheus"}
    metrics_path_list = [part for part in workload_config.metrics_path.split("/") if part]
    return {
        "management.endpoints.web.exposure.include": "prometheus",
        "management.server.port": str(workload_config.metrics_port),
        "management.endpoints.web.base-path": f"/{'/'.join(metrics_path_list[:-1])}",
        "management.endpoints.web.path-mapping.prometheus": metrics_path_list[-1],
    }


def generate_oauth_env(
    framework: str,  # pylint: disable=unused-argument
    relation_data: "PaaSOAuthRelationData | None" = None,
    oauth_config: "OAuthRelationConfig | None" = None,  # pylint: disable=unused-argument
) -> dict[str, str]:
    """Generate environment variable from PaaSOAuthRelationData.

    Args:
        framework: The charm framework name.
        relation_data: The charm Oauth integration relation data.
        oauth_config: Static settings; Spring uses the registered redirect URI instead.

    Returns:
        Default Oauth environment mappings if PaaSOAuthRelationData is available, empty
        dictionary otherwise.
    """
    if not relation_data:
        return {}

    provider_name = relation_data.provider_name
    return {
        f"spring.security.oauth2.client.registration.{provider_name}.client-id": relation_data.client_id,
        f"spring.security.oauth2.client.registration.{provider_name}.client-secret": relation_data.client_secret,
        f"spring.security.oauth2.client.registration.{provider_name}.redirect-uri": relation_data.redirect_uri,
        f"spring.security.oauth2.client.registration.{provider_name}.scope": ",".join(
            relation_data.scopes.split()
        ),
        f"spring.security.oauth2.client.registration.{provider_name}.user-name-attribute": relation_data.user_name_attribute,
        f"spring.security.oauth2.client.provider.{provider_name}.authorization-uri": relation_data.authorization_endpoint,
        f"spring.security.oauth2.client.provider.{provider_name}.issuer-uri": relation_data.issuer_url,
        f"spring.security.oauth2.client.provider.{provider_name}.jwk-set-uri": relation_data.jwks_endpoint,
        f"spring.security.oauth2.client.provider.{provider_name}.token-uri": relation_data.token_endpoint,
        f"spring.security.oauth2.client.provider.{provider_name}.user-info-uri": relation_data.userinfo_endpoint,
        f"spring.security.oauth2.client.provider.{provider_name}.user-name-attribute": relation_data.user_name_attribute,
        f"spring.security.oauth2.client.registration.{provider_name}.authorization-grant-type": "authorization_code",
    }


def generate_db_env(
    database_name: str, relation_data: "PaaSDatabaseRelationData | None" = None
) -> dict[str, str]:
    """Generate environment variable from Database relation data.

    Args:
        database_name: The name of the database, i.e. POSTGRESQL.
        relation_data: The charm database integration relation data.

    Returns:
        Default database environment mappings if DatabaseRelationData is available, empty
        dictionary otherwise.
    """
    envvars = base_generate_db_env(database_name, relation_data)
    if not relation_data:
        return envvars
    uri = relation_data.uris.split(",")[0]
    parsed = urlparse(uri)
    if database_name in ("mysql", "postgresql"):
        envvars.update(
            {
                "spring.datasource.url": f"jdbc:{parsed.scheme}://{parsed.hostname}:{parsed.port}{parsed.path}",
                "spring.jpa.hibernate.ddl-auto": "none",
            }
        )
        if parsed.username:
            envvars["spring.datasource.username"] = parsed.username
        if parsed.password:
            envvars["spring.datasource.password"] = parsed.password
        return envvars
    if database_name == "mongodb":
        return {"spring.data.mongodb.uri": uri}
    logger.warning(
        "Unknown database relation %s, no environment variables generated", database_name
    )
    return {}


class SpringRabbitMQRelation(RabbitMQRelation):
    """Modified `RabbitMQRelation` to produce environment vars for Spring framework."""

    @staticmethod
    def _generate_rabbitmq_env(
        relation_data: "PaaSRabbitMQRelationData | None" = None,
    ) -> dict[str, str]:
        """Generate environment variable from RabbitMQ relation data.

        Args:
            relation_data: The charm RabbitMQ integration relation data.

        Returns:
            RabbitMQ environment mappings if RabbitMQ relation data is available, empty
            dictionary otherwise.
        """
        if not relation_data:
            return {}
        return {
            "spring.rabbitmq.virtual-host": relation_data.vhost,
            "spring.rabbitmq.username": relation_data.username,
            "spring.rabbitmq.password": relation_data.password,
            "spring.rabbitmq.host": relation_data.hostname,
            "spring.rabbitmq.port": str(relation_data.port),
        }


class SpringTracingRelation(TracingRelation):
    """Modified `TracingRelation` to produce environment vars for Spring framework."""

    @staticmethod
    def _generate_tracing_env(
        relation_data: "PaaSTracingRelationData | None" = None,
    ) -> dict[str, str]:
        """Generate environment variables from Tracing relation data.

        Metrics are exposed to Prometheus through the actuator endpoint and logs are sent to Loki,
        so the OTEL metrics and logs exporters are always disabled and only traces are exported.

        Args:
            relation_data: The charm tracing integration relation data.

        Returns:
            Tempo tracing environment mappings if relation data is available, with the OTEL
            metrics and logs exporters always disabled.
        """
        env = {"OTEL_METRICS_EXPORTER": "none", "OTEL_LOGS_EXPORTER": "none"}
        if not relation_data:
            return {**env, "OTEL_TRACES_EXPORTER": "none"}
        return {
            **env,
            "OTEL_TRACES_EXPORTER": "otlp",
            **TracingRelation._generate_tracing_env(relation_data),
        }


class SpringValkeyRelation(ValkeyRelation):
    """Modified `ValkeyRelation` to produce environment vars for Spring framework."""

    @staticmethod
    def _generate_valkey_env(
        relation_data: ValkeyResponseModel | None = None,
    ) -> dict[str, str]:
        """Generate Spring Boot environment variables from Valkey relation data.

        Args:
            relation_data: The charm Valkey integration relation data.

        Returns:
            Spring Boot Valkey environment mappings if relation data is available, empty
            dictionary otherwise.
        """
        base_env = ValkeyRelation._generate_valkey_env(relation_data)

        if 0 == len(base_env):
            return base_env

        env = {
            "spring.data.valkey.url": base_env["VALKEY_DB_CONNECT_STRING"],
            "spring.data.valkey.host": base_env["VALKEY_DB_HOSTNAME"],
            "spring.data.valkey.port": base_env["VALKEY_DB_PORT"],
        }
        if username := base_env.get("VALKEY_DB_USERNAME"):
            env["spring.data.valkey.username"] = username
        if password := base_env.get("VALKEY_DB_PASSWORD"):
            env["spring.data.valkey.password"] = password
        return env


class SpringS3Relation(S3Relation):
    """Modified `S3Relation` to produce environment vars for Spring framework."""

    @staticmethod
    def _generate_s3_env(
        relation_data: "PaaSS3RelationData | None" = None,
    ) -> dict[str, str]:
        """Generate Spring Boot environment variables from S3 relation data.

        Args:
            relation_data: The charm S3 integration relation data.

        Returns:
            S3 environment mappings if S3 relation data is available, empty
            dictionary otherwise.
        """
        if not relation_data:
            return {}
        env = {
            "spring.cloud.aws.credentials.accessKey": relation_data.access_key,
            "spring.cloud.aws.credentials.secretKey": relation_data.secret_key,
            "spring.cloud.aws.s3.bucket": relation_data.bucket,
        }
        if relation_data.region:
            env["spring.cloud.aws.region.static"] = relation_data.region
        if relation_data.endpoint:
            env["spring.cloud.aws.s3.endpoint"] = relation_data.endpoint

        return env


class SpringSamlRelation(SamlRelation):
    """Modified `SamlRelation` to produce environment vars for Spring framework.

    Spring Boot reads the signing certificate from a file. The certificate is written
    to the workload container before each restart of the workload, and removed when the
    SAML relation no longer provides one.

    Attrs:
        SAML_CERT_PATH: Path in the workload container of the signing certificate file.
    """

    SAML_CERT_PATH = pathlib.Path("/tmp/paas-charm/saml.cert")  # nosec: B108

    def setup(self, on_change: OnChange) -> None:
        """Wire the SAML data events and the restart event that writes the certificate.

        Args:
            on_change: callback requesting a reconcile/``restart``.
        """
        super().setup(on_change)
        # A relation only knows its charm as an ops.CharmBase. The framework charm that
        # owns this relation is a PaasCharm, so its events include pre_restart.
        charm = typing.cast(PaasCharm, self.charm)
        self.charm.framework.observe(charm.on.pre_restart, self._sync_certificate)

    def gen_environment(self) -> dict[str, str]:
        """Return the Spring Boot environment variables.

        Returns:
            A mapping of environment variable names to values.
        """
        return self._generate_saml_env(self.get_relation_data())

    def _sync_certificate(self, _: RestartEvent) -> None:
        """Write or remove the signing certificate before the workload restarts.

        The certificate is removed when the relation is gone or provides no certificate.
        """
        relation_data = self.get_relation_data()
        container = self.charm.unit.get_container(self.context.container_name)
        certificate = relation_data.signing_certificate if relation_data else None
        if not certificate:
            if container.exists(self.SAML_CERT_PATH):
                container.remove_path(self.SAML_CERT_PATH)
            return
        if not certificate.startswith("-----BEGIN CERTIFICATE-----"):
            certificate = f"-----BEGIN CERTIFICATE-----\n{certificate}\n-----END CERTIFICATE-----"
        container.push(self.SAML_CERT_PATH, certificate, make_dirs=True)

    @staticmethod
    def _generate_saml_env(
        relation_data: "PaaSSAMLRelationData | None" = None,
    ) -> dict[str, str]:
        """Generate Spring Boot environment variables from SAML relation data.

        Args:
            relation_data: The charm SAML integration relation data.

        Returns:
            SAML environment mappings if SAML relation data is available, empty
            dictionary otherwise.
        """
        if not relation_data:
            return {}

        env = {
            "spring.security.saml2.relyingparty.registration.testentity.assertingparty.metadata-uri": relation_data.metadata_url.unicode_string(),
            "spring.security.saml2.relyingparty.registration.testentity.entity-id": relation_data.entity_id,
        }
        if relation_data.single_sign_on_redirect_url:
            env[
                "spring.security.saml2.relyingparty.registration.testentity.assertingparty.singlesignin.url"
            ] = relation_data.single_sign_on_redirect_url

        if relation_data.signing_certificate:
            env[
                "spring.security.saml2.relyingparty.registration.testentity.assertingparty.verification.credentials[0].certificate-location"
            ] = f"file:{SpringSamlRelation.SAML_CERT_PATH}"

        return env


class SpringOpenSearchRelation(OpenSearchRelation):
    """Modified `OpenSearchRelation` to produce properties for spring-data-opensearch-starter."""

    @staticmethod
    def _generate_opensearch_env(
        relation_data: PaaSOpenSearchRelationData | None,
    ) -> dict[str, str]:
        """Generate spring-data-opensearch-starter properties from OpenSearch relation data.

        OpenSearch only serves HTTPS, so every endpoint uses the https scheme, and the
        application trusts the provider's CA chain through the ``opensearch`` SSL bundle.

        Args:
            relation_data: The provider's connection details.

        Returns:
            Spring Boot OpenSearch properties if relation data is available, empty dictionary
            otherwise.
        """
        if not relation_data:
            return {}
        return {
            "opensearch.uris": ",".join(
                f"https://{endpoint}" for endpoint in relation_data.endpoints.split(",")
            ),
            "opensearch.username": relation_data.username,
            "opensearch.password": relation_data.password,
            "opensearch.restclient.ssl.bundle": "opensearch",
            "spring.ssl.bundle.pem.opensearch.truststore.certificate": relation_data.tls_ca,
        }


class SpringOpenfgaRelation(OpenfgaRelation):
    """Modified `OpenfgaRelation` to produce environment vars for Spring framework."""

    @staticmethod
    def _generate_openfga_env(
        relation_data: "OpenfgaProviderAppData | None" = None,
    ) -> dict[str, str]:
        """Generate environment variable from OpenFGA relation data.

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
                ("openfga.store-id", relation_data.store_id),
                ("openfga.credentials.method", "API_TOKEN"),
                ("openfga.credentials.config.api-token", relation_data.token),
                ("openfga.api-url", relation_data.http_api_url),
            )
            if v is not None
        }


class SpringSmtpRelation(SmtpRelation):
    """Modified `SmtpRelation` to produce environment vars for Spring framework."""

    @staticmethod
    def _generate_smtp_env(relation_data: "SmtpRelationData | None" = None) -> dict[str, str]:
        """Generate environment variable from SMTP relation data.

        Args:
            relation_data: The charm SMTP integration relation data.

        Returns:
            SMTP environment mappings if SMTP relation data is available, empty
            dictionary otherwise.
        """
        if not relation_data:
            return {}
        env = {
            "spring.mail.host": relation_data.host,
            "spring.mail.port": str(relation_data.port),
            "spring.mail.properties.mail.smtp.auth": str(
                relation_data.auth_type.value != "none"
            ).lower(),
            "spring.mail.properties.mail.smtp.starttls.enable": str(
                relation_data.transport_security.value == "starttls"
            ).lower(),
        }
        if relation_data.user:
            env["spring.mail.username"] = f"{relation_data.user}@{relation_data.domain}"
        if relation_data.password:
            env["spring.mail.password"] = relation_data.password
        return env


class SpringBootApp(App):
    """Spring Boot application with custom environment variable mappers.

    Attributes:
        generate_db_env: Maps database connection information to environment variables.
        generate_prometheus_env: Maps Prometheus connection information to environment variables.
        generate_oauth_env: Maps Oauth connection information to environment variables.
    """

    generate_db_env = staticmethod(generate_db_env)
    generate_prometheus_env = staticmethod(generate_prometheus_env)
    generate_oauth_env = staticmethod(generate_oauth_env)

    def _framework_environment(self) -> dict[str, str]:
        """Build the config/framework layer with Spring Boot-specific settings.

        Relation outputs and explicit mappings are applied afterward.

        Returns:
            Config and library-owned variables before relations and explicit mappings.
        """
        env = super()._framework_environment()
        env.pop("METRICS_PORT", None)
        env.pop("METRICS_PATH", None)
        # Name of the profiles field in SpringBootConfig
        profiles_field = "app_profiles"
        if (
            profiles_field in self._charm_state.framework_config
            and profiles_field not in self._mapped_framework_config_fields()
        ):
            env["spring.profiles.active"] = str(self._charm_state.framework_config[profiles_field])
        # Required because of the strip prefix in the ingress configuration.
        env["server.forward-headers-strategy"] = "framework"
        return env


class Charm(PaasCharm):
    """Spring Boot Charm service.

    Attrs:
        framework_config_class: Base class for framework configuration.
        paas_config_framework_fields: Mapping from framework fields to paas-config fields.
        builtin_relations: Built-in relation classes with Spring Boot-specific behavior.
    """

    framework_config_class = SpringBootConfig
    builtin_relations = [
        SpringValkeyRelation,
        SpringS3Relation,
        SpringSamlRelation,
        SpringOpenSearchRelation,
        SpringOpenfgaRelation,
        SpringRabbitMQRelation,
        SpringSmtpRelation,
        SpringTracingRelation,
        HttpProxyRelation,
    ]
    paas_config_framework_fields = {
        "server_port": "port",
    }

    def __init__(self, framework: ops.Framework) -> None:
        """Initialize the SpringBootConfig charm.

        Args:
            framework: operator framework.
        """
        super().__init__(framework=framework, framework_name="spring-boot")

    @property
    def _workload_config(self) -> WorkloadConfig:
        """Return an WorkloadConfig instance."""
        framework_name = self._framework_name
        base_dir = pathlib.Path("/app")
        framework_config = typing.cast(SpringBootConfig, self.get_framework_config())
        metrics_port, metrics_path = self._paas_config.metrics_endpoint(
            default_port=8080, default_path="/actuator/prometheus"
        )

        return WorkloadConfig(
            framework=framework_name,
            container_name=WORKLOAD_CONTAINER_NAME,
            port=framework_config.server_port,
            base_dir=base_dir,
            app_dir=base_dir,
            state_dir=self._state_dir,
            service_name=framework_name,
            unit_name=self.unit.name,
            metrics_path=metrics_path,
            metrics_port=metrics_port,
        )

    def _create_app(self) -> App:
        """Build a App instance.

        Returns:
            A new App instance.
        """
        charm_state = self._create_charm_state()
        return SpringBootApp(
            container=self._container,
            charm_state=charm_state,
            workload_config=self._workload_config,
            database_migration=self._database_migration,
        )

    def get_cos_default_dir(self) -> pathlib.Path:
        """Return the directory with COS related files.

        Returns:
            Return the directory with COS related files.
        """
        return (pathlib.Path(__file__).parent / "cos").absolute()
