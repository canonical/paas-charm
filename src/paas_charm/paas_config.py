# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Module for reading and validating the paas-config.yaml configuration file."""

import enum
import logging
import pathlib
import typing
from collections import Counter

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from paas_charm import env_templates
from paas_charm.exceptions import PaasConfigError
from paas_charm.utils import build_validation_error_message

logger = logging.getLogger(__name__)

CONFIG_FILE_NAME = "paas-config.yaml"


class LoggingFormat(str, enum.Enum):
    """Valid values for the ``framework_logging_format`` paas-config option.

    Inherits from ``str`` so that Pydantic can coerce plain YAML strings (e.g.
    ``"json"``) into enum members, and so that enum values compare equal to
    their string equivalents.

    Attributes:
        NONE: No structured logging format; use the framework default.
        JSON: Structured JSON logging using OTEL semantic conventions.
    """

    NONE = "none"
    JSON = "json"


# Mapping of LoggingFormat to the set of frameworks that support it.
FRAMEWORKS_SUPPORTING_LOGGING_FORMAT: dict[LoggingFormat, set[str]] = {
    LoggingFormat.JSON: {"fastapi", "flask", "django"},
}


class StaticConfig(BaseModel):
    """Prometheus static configuration for scrape targets.

    Attributes:
        targets: List of target hosts to scrape (e.g., ["*:8000", "localhost:9090"]).
                 Supports @scheduler placeholder for targeting scheduler unit (unit 0).
        labels: Optional labels to assign to all metrics from these targets.
        model_config: Pydantic model configuration.
    """

    targets: typing.List[str] = Field(description="List of target hosts to scrape")
    labels: typing.Dict[str, str] | None = Field(
        default=None, description="Labels assigned to all metrics scraped from the targets"
    )

    model_config = ConfigDict(extra="forbid")

    @field_validator("targets")
    @classmethod
    def validate_scheduler_format(cls, targets: typing.List[str]) -> typing.List[str]:
        """Validate @scheduler placeholder format.

        Args:
            targets: List of target strings to validate.

        Returns:
            The validated targets list.

        Raises:
            ValueError: If @scheduler format is invalid (must be @scheduler:PORT).
        """
        for target in targets:
            if target.startswith("@scheduler"):
                if not target.startswith("@scheduler:"):
                    raise ValueError(
                        f"Invalid @scheduler format '{target}': must include port (@scheduler:PORT)"
                    )
                port_str = target.split(":", 1)[1]
                if not port_str or not port_str.isdigit():
                    raise ValueError(f"Invalid @scheduler format '{target}': port must be numeric")
        return targets


class ScrapeConfig(BaseModel):
    """Prometheus scrape job configuration.

    Attributes:
        job_name: Job name assigned to scraped metrics.
        metrics_path: HTTP resource path on which to fetch metrics from targets.
        static_configs: List of statically configured targets for this job.
        model_config: Pydantic model configuration.
    """

    job_name: str = Field(description="Job name assigned to scraped metrics")
    metrics_path: str = Field(
        default="/metrics",
        description="HTTP resource path on which to fetch metrics",
    )
    static_configs: typing.List[StaticConfig] = Field(
        description="List of labeled statically configured targets for this job"
    )

    model_config = ConfigDict(extra="forbid")


class PrometheusConfig(BaseModel):
    """Prometheus configuration section.

    Attributes:
        scrape_configs: List of scrape job configurations.
        model_config: Pydantic model configuration.
    """

    scrape_configs: typing.List[ScrapeConfig] | None = Field(
        default=None, description="List of scrape job configurations"
    )

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_unique_job_names(self) -> "PrometheusConfig":
        """Validate that all job_names are unique.

        Returns:
            The validated PrometheusConfig instance.

        Raises:
            ValueError: If duplicate job_names are found.
        """
        if not self.scrape_configs:
            return self

        job_names = Counter(sc.job_name for sc in self.scrape_configs)
        duplicates = [name for name, count in job_names.items() if count > 1]

        if duplicates:
            raise ValueError(
                f"Duplicate job_name values found in prometheus.scrape_configs: "
                f"{', '.join(sorted(duplicates))}. Each job must have a unique name."
            )

        return self


class EnvVarConfig(BaseModel):
    """Environment variable name for a non-secret charm configuration option.

    Attributes:
        env_var: Complete environment variable name.
        model_config: Pydantic model configuration.
    """

    env_var: str = Field(alias="env-var")
    model_config = ConfigDict(extra="forbid", strict=True)


class SecretEnvVarsConfig(BaseModel):
    """Environment variable names for a secret charm configuration option.

    Attributes:
        secret_env_vars: Secret content keys mapped to complete environment variable names.
        model_config: Pydantic model configuration.
    """

    secret_env_vars: dict[str, str] = Field(alias="secret-env-vars")
    model_config = ConfigDict(extra="forbid", strict=True)


class ConfigOptions(BaseModel):
    """Settings for existing charm configuration options.

    Attributes:
        options: Exact charm configuration option names mapped to their settings.
        model_config: Pydantic model configuration.
    """

    options: dict[str, EnvVarConfig | SecretEnvVarsConfig] = Field(default_factory=dict)
    model_config = ConfigDict(extra="forbid", strict=True)

    @model_validator(mode="after")
    def validate_destinations(self) -> "ConfigOptions":
        """Validate destination names and reject ambiguous mappings.

        Returns:
            The validated configuration.

        Raises:
            ValueError: If a destination is invalid or used by multiple sources.
        """
        destinations: dict[str, str] = {}
        for option, mapping in self.options.items():  # pylint: disable=no-member
            entries = (
                mapping.secret_env_vars.items()
                if isinstance(mapping, SecretEnvVarsConfig)
                else [(None, mapping.env_var)]
            )
            for key, destination in entries:
                source = option if key is None else f"{option}.{key}"
                if not destination or "\0" in destination or "=" in destination:
                    raise ValueError(
                        f"Invalid environment variable name for {source!r} in {CONFIG_FILE_NAME}: "
                        "destination names must be non-empty and contain neither '=' nor NUL"
                    )
                if destination in destinations:
                    raise ValueError(
                        f"Environment variable {destination!r} is mapped from both "
                        f"{destinations[destination]!r} and {source!r}"
                    )
                destinations[destination] = source
        return self

    def validate_sources(self, options: dict, unsupported: set[str]) -> None:
        """Validate sources against charm configuration metadata.

        Args:
            options: Charm configuration option metadata.
            unsupported: Option names without mappable environment outputs.

        Raises:
            PaasConfigError: If an option is unknown, unsupported, or has the wrong mapping shape.
        """
        for option, mapping in self.options.items():  # pylint: disable=no-member
            if option not in options:
                raise PaasConfigError(
                    f"{CONFIG_FILE_NAME}: config.options references unknown "
                    f"charm configuration option {option!r}"
                )
            if option in unsupported:
                raise PaasConfigError(
                    f"{CONFIG_FILE_NAME}: config.options cannot map option {option!r}: "
                    "it has no configuration-derived environment output"
                )
            normalized = option.replace("-", "_")
            for other in options:
                if other != option and other.replace("-", "_") == normalized:
                    raise PaasConfigError(
                        f"{CONFIG_FILE_NAME}: config.options cannot distinguish charm configuration "
                        f"options {option!r} and {other!r}: hyphens and underscores are "
                        "treated identically internally"
                    )
            is_secret = options[option]["type"] == "secret"
            if is_secret != isinstance(mapping, SecretEnvVarsConfig):
                expected = "secret-env-vars" if is_secret else "env-var"
                raise PaasConfigError(
                    f"{CONFIG_FILE_NAME}: config.options.{option} must use {expected!r}"
                )


class RelationConfig(BaseModel):
    """Base class for static per-endpoint relation settings in paas-config.yaml.

    Subclasses define the schema for a specific Juju relation interface and are
    registered in :data:`RELATION_CONFIG_BY_INTERFACE`.

    Attributes:
        model_config: Pydantic model configuration.
    """

    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)


PRIMARY_INGRESS_ENDPOINT = "ingress"

RelationConfigT = typing.TypeVar("RelationConfigT", bound=RelationConfig)


class IngressRelationConfig(RelationConfig):
    """Static settings that the charm sends to an ingress provider.

    Attributes:
        port: Optional workload port that a secondary ingress endpoint routes to. Defaults to
            the workload application port. The primary ``ingress`` endpoint does not accept it.
    """

    port: int | None = Field(default=None, gt=0, le=65535)


class OAuthRelationConfig(RelationConfig):
    """Static settings that the charm sends to an OAuth provider.

    Attributes:
        redirect_path: Path component of the redirect URI, appended to the application base URL.
        scopes: Scopes requested from the provider. Must include ``openid``.
    """

    redirect_path: str = Field(default="/callback", alias="redirect-path", min_length=1)
    scopes: list[str] = Field(default_factory=lambda: ["openid", "profile", "email"])

    @field_validator("scopes")
    @classmethod
    def _validate_scopes(cls, scopes: list[str]) -> list[str]:
        """Validate the requested scopes.

        Args:
            scopes: The requested scopes.

        Returns:
            The validated scopes.

        Raises:
            ValueError: If a scope is empty or contains whitespace, or ``openid`` is missing.
        """
        for scope in scopes:
            if not scope or any(char.isspace() for char in scope):
                raise ValueError(
                    f"invalid OAuth scope {scope!r}: must be non-empty without spaces"
                )
        if "openid" not in scopes:
            raise ValueError("scopes must include 'openid'")
        return scopes


class OpenSearchConfig(RelationConfig):
    """Settings for the built-in opensearch relation.

    Attributes:
        extra_user_roles: Roles that the relation requests. Only ``admin`` is accepted.
        model_config: Pydantic model configuration.
    """

    extra_user_roles: typing.Literal["admin"] = Field(
        alias="extra-user-roles",
        description="Extra user roles that the relation requests. Only 'admin' is accepted.",
    )

    model_config = ConfigDict(extra="forbid", strict=True)


def _reject_primary_ingress_port(
    endpoint: str, config_cls: type[RelationConfig], raw: object
) -> None:
    """Reject a port override on the primary ingress endpoint.

    Args:
        endpoint: Endpoint name of the relation entry.
        config_cls: Relation config class resolved for the endpoint.
        raw: Raw YAML mapping or pre-built relation config for the endpoint.

    Raises:
        PaasConfigError: If the primary ingress endpoint sets a port.
    """
    if endpoint != PRIMARY_INGRESS_ENDPOINT or config_cls is not IngressRelationConfig:
        return
    if isinstance(raw, IngressRelationConfig):
        port_set = raw.port is not None
    else:
        port_set = isinstance(raw, dict) and raw.get("port") is not None
    if port_set:
        raise PaasConfigError(
            f"Invalid {CONFIG_FILE_NAME}: relations.{endpoint}.port is not supported; "
            "the primary ingress always uses the application port "
            "(set the top-level 'port' instead)"
        )


RELATION_CONFIG_BY_INTERFACE: dict[str, type[RelationConfig]] = {
    "ingress": IngressRelationConfig,
    "oauth": OAuthRelationConfig,
    "opensearch_client": OpenSearchConfig,
}


def _resolve_relation_config_cls(
    endpoint: str,
    relation_interfaces: typing.Mapping[str, str | None],
) -> type[RelationConfig]:
    """Return the :class:`RelationConfig` subclass for a declared relation endpoint.

    Args:
        endpoint: Relation endpoint name.
        relation_interfaces: Mapping of declared endpoint names to Juju interface names.

    Returns:
        The :class:`RelationConfig` subclass registered for the endpoint's interface.

    Raises:
        PaasConfigError: If the endpoint is unknown or its interface does not accept settings.
    """
    if endpoint not in relation_interfaces:
        raise PaasConfigError(
            f"{CONFIG_FILE_NAME}: relations references unknown endpoint {endpoint!r}"
        )
    interface = relation_interfaces[endpoint]
    config_cls = RELATION_CONFIG_BY_INTERFACE.get(interface) if interface is not None else None
    if config_cls is None:
        supported = ", ".join(repr(name) for name in sorted(RELATION_CONFIG_BY_INTERFACE))
        raise PaasConfigError(
            f"{CONFIG_FILE_NAME}: relations.{endpoint} is not supported: interface "
            f"{interface!r} does not accept settings (supported: {supported})"
        )
    return config_cls


class PaasConfig(BaseModel):
    """Configuration from paas-config.yaml file.

    Attributes:
        prometheus: Prometheus-related configuration.
        framework_logging_format: Structured logging format for the framework server.
            Defaults to ``LoggingFormat.NONE`` (framework default logging).
            ``LoggingFormat.JSON`` ("json") is supported for FastAPI, Flask, and Django.
        model_config: Pydantic model configuration.
        port: Optional override for the port on which the application server listens.
        metrics_port: Optional override for the port on which the application serves metrics.
        metrics_path: Optional override for the path on which the application serves metrics.
        config: Settings for existing charm configuration options.
        relations: Static settings sent to related applications, keyed by endpoint name.
        env: Workload environment variables rendered from templates over relation data,
            charm configuration and application settings.
    """

    prometheus: PrometheusConfig | None = Field(
        default=None, description="Prometheus configuration"
    )
    config: ConfigOptions = Field(default_factory=ConfigOptions)
    relations: dict[str, RelationConfig] = Field(
        default_factory=dict,
        description="Static settings sent to related applications, keyed by endpoint name.",
    )
    env: dict[str, str] = Field(
        default_factory=dict,
        description="Workload environment variables rendered from Jinja templates.",
    )
    framework_logging_format: LoggingFormat = Field(
        default=LoggingFormat.NONE,
        description="Structured logging format for the framework server (e.g. 'json').",
    )

    port: int = Field(
        default=8080,
        gt=0,
        le=65535,
        description="Port on which the application server listens.",
    )
    metrics_port: int = Field(
        default=8080,
        alias="metrics-port",
        gt=0,
        le=65535,
        description="Port on which the application serves metrics.",
    )
    metrics_path: str = Field(
        default="/metrics",
        alias="metrics-path",
        description="HTTP resource path on which the application serves metrics.",
    )

    @field_validator("relations", mode="before")
    @classmethod
    def _validate_relations(cls, value: object, info: ValidationInfo) -> object:
        """Dispatch and validate each relation entry by its Juju interface name.

        Uses ``relation_interfaces`` from the Pydantic validation context to pick the
        concrete :class:`RelationConfig` subclass from :data:`RELATION_CONFIG_BY_INTERFACE`.
        Pre-constructed :class:`RelationConfig` instances are accepted directly when no
        context is provided.

        Args:
            value: Raw ``relations`` mapping from YAML or Python callers.
            info: Pydantic validation info carrying optional ``relation_interfaces`` context.

        Returns:
            Validated mapping of endpoint name to concrete :class:`RelationConfig` instance.

        Raises:
            PaasConfigError: If a relation entry cannot be resolved or fails schema validation.
        """
        if not isinstance(value, dict) or not value:
            return value

        interfaces: typing.Mapping[str, str | None] | None = (
            info.context.get("relation_interfaces") if isinstance(info.context, dict) else None
        )
        validated: dict[str, RelationConfig] = {}
        for endpoint, raw in value.items():
            if not isinstance(endpoint, str):
                raise PaasConfigError(
                    f"{CONFIG_FILE_NAME}: relation endpoint name must be a string, got {endpoint!r}"
                )
            if interfaces is None:
                if isinstance(raw, RelationConfig):
                    validated[endpoint] = raw
                    continue
                raise PaasConfigError(
                    f"{CONFIG_FILE_NAME}: relation_interfaces context is required to validate "
                    f"relations.{endpoint}"
                )
            config_cls = _resolve_relation_config_cls(endpoint, interfaces)
            _reject_primary_ingress_port(endpoint, config_cls, raw)
            if isinstance(raw, RelationConfig):
                if not isinstance(raw, config_cls):
                    raise PaasConfigError(
                        f"{CONFIG_FILE_NAME}: relations.{endpoint} expected {config_cls.__name__} "
                        f"for interface {interfaces[endpoint]!r}, got {type(raw).__name__}"
                    )
                validated[endpoint] = raw
                continue
            try:
                validated[endpoint] = config_cls.model_validate(raw)
            except ValidationError as exc:
                details = build_validation_error_message(exc, prefix=f"relations.{endpoint}.")
                error_msg = f"Invalid {CONFIG_FILE_NAME}: {details.short}"
                logger.error("%s: %s", error_msg, details.long)
                raise PaasConfigError(error_msg) from exc
        return validated

    @field_validator("framework_logging_format", mode="before")
    @classmethod
    def _coerce_none_to_logging_format_none(cls, v: object) -> object:
        """Coerce a missing/null YAML value to ``LoggingFormat.NONE``.

        Args:
            v: The raw field value from YAML (may be ``None`` when the key is
               absent or explicitly set to ``null``).

        Returns:
            ``LoggingFormat.NONE`` if *v* is ``None``, otherwise *v* unchanged.
        """
        return LoggingFormat.NONE if v is None else v

    @field_validator("env")
    @classmethod
    def _validate_env(cls, env: dict[str, str]) -> dict[str, str]:
        """Validate environment variable names and template syntax.

        Args:
            env: Environment variable names mapped to templates.

        Returns:
            The validated mapping.

        Raises:
            ValueError: If a name or template is invalid.
        """
        for name, template in env.items():
            if not name or "\0" in name or "=" in name:
                raise ValueError(
                    f"invalid environment variable name {name!r}: "
                    "names must be non-empty and contain neither '=' nor NUL"
                )
            try:
                env_templates.parse(template)
            except ValueError as exc:
                raise ValueError(f"{name}: {exc}") from exc
        return env

    def get_relation_config(
        self, endpoint: str, config_type: type[RelationConfigT]
    ) -> RelationConfigT | None:
        """Return the typed configuration for a relation endpoint, if present.

        Args:
            endpoint: Relation endpoint name.
            config_type: Expected :class:`RelationConfig` subclass.

        Returns:
            The endpoint's configuration instance, or ``None`` if the endpoint is not configured.

        Raises:
            TypeError: If the endpoint is configured with a different :class:`RelationConfig` type.
        """
        config = self.relations.get(endpoint)  # pylint: disable=no-member
        if config is None:
            return None
        if not isinstance(config, config_type):
            raise TypeError(
                f"relations.{endpoint} is {type(config).__name__}, "
                f"expected {config_type.__name__}"
            )
        return config

    def application_port(self, *, default_port: int) -> int:
        """Return the configured application port or the framework default.

        Args:
            default_port: Framework-specific application port.

        Returns:
            The configured application port when explicitly set, otherwise the framework default.
        """
        return self.port if "port" in self.model_fields_set else default_port

    def metrics_endpoint(self, *, default_port: int, default_path: str) -> tuple[int, str]:
        """Return the configured workload metrics endpoint or framework defaults.

        Args:
            default_port: Framework-specific metrics port.
            default_path: Framework-specific metrics path.

        Returns:
            The resolved metrics port and path.
        """
        port = self.metrics_port if "metrics_port" in self.model_fields_set else default_port
        path = self.metrics_path if "metrics_path" in self.model_fields_set else default_path
        return port, path

    model_config = ConfigDict(extra="forbid", populate_by_name=True, hide_input_in_errors=True)


def read_paas_config(
    relation_interfaces: typing.Mapping[str, str | None],
    charm_root: pathlib.Path | None = None,
) -> PaasConfig:
    """Read and validate the paas-config.yaml file.

    Args:
        relation_interfaces: Mapping of declared relation endpoint names to their
            Juju interface names.
        charm_root: Path to the charm root directory. If None, uses current directory.

    Returns:
        PaasConfig object. Returns empty PaasConfig() if file doesn't exist or is empty.

    Raises:
        PaasConfigError: If the file exists but is invalid (malformed YAML
            or schema validation error).
    """
    if charm_root is None:
        charm_root = pathlib.Path.cwd()

    config_path = charm_root / CONFIG_FILE_NAME

    if not config_path.exists():
        logger.info("No %s file found, using default configuration", CONFIG_FILE_NAME)
        return PaasConfig()

    try:
        with config_path.open("r", encoding="utf-8") as config_file:
            config_data = yaml.safe_load(config_file) or {}
    except yaml.YAMLError as exc:
        error_msg = f"Invalid YAML in {CONFIG_FILE_NAME}: {exc}"
        logger.error(error_msg)
        raise PaasConfigError(error_msg) from exc
    except (OSError, IOError) as exc:
        error_msg = f"Failed to read {CONFIG_FILE_NAME}: {exc}"
        logger.error(error_msg)
        raise PaasConfigError(error_msg) from exc

    try:
        return PaasConfig.model_validate(
            config_data, context={"relation_interfaces": relation_interfaces}
        )
    except ValidationError as exc:
        error_details = build_validation_error_message(exc)
        error_msg = f"Invalid {CONFIG_FILE_NAME}: {error_details.short}"
        logger.error("%s: %s", error_msg, error_details.long)
        raise PaasConfigError(error_msg) from exc
