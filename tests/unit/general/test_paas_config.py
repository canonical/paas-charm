# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for paas_config module."""

# Pylint resolves Pydantic model fields as FieldInfo rather than their annotated types.
# pylint: disable=no-member

import json
import pathlib
import tempfile
import typing
from unittest.mock import patch

import pytest
import yaml
from ops import testing
from pydantic import ValidationError

from examples.django.charm.src.charm import DjangoCharm
from examples.expressjs.charm.src.charm import ExpressJSCharm
from examples.fastapi.charm.src.charm import FastAPICharm
from examples.flask.charm.src.charm import FlaskCharm
from examples.go.charm.src.charm import GoCharm
from examples.springboot.charm.src.charm import SpringBootCharm
from paas_charm.exceptions import PaasConfigError
from paas_charm.opensearch import OpenSearchRelation
from paas_charm.paas_config import (
    CONFIG_FILE_NAME,
    FRAMEWORKS_SUPPORTING_LOGGING_FORMAT,
    ConfigOptions,
    LoggingFormat,
    OpenSearchConfig,
    PaasConfig,
    PrometheusConfig,
    ScrapeConfig,
    StaticConfig,
    read_paas_config,
)

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent.parent


class TestPaasConfig:
    """Tests for PaasConfig Pydantic model."""

    def test_valid_config_minimal(self):
        """Test valid minimal configuration (empty)."""
        config = PaasConfig()
        assert config.model_fields_set == set()
        assert config.prometheus is None
        assert config.framework_logging_format is LoggingFormat.NONE
        assert config.port == 8080
        assert config.metrics_port == 8080
        assert config.metrics_path == "/metrics"

    def test_valid_config_with_prometheus(self):
        """Test valid configuration with prometheus section."""
        config = PaasConfig(
            prometheus={
                "scrape_configs": [
                    {"job_name": "test", "static_configs": [{"targets": ["*:8000"]}]}
                ]
            },
            port=9090,
        )
        assert config.prometheus is not None
        prometheus = typing.cast(PrometheusConfig, config.prometheus)
        assert prometheus.scrape_configs is not None
        assert len(prometheus.scrape_configs) == 1
        assert prometheus.scrape_configs[0].job_name == "test"
        assert config.port == 9090

    def test_valid_config_with_opensearch(self):
        """
        arrange: a valid opensearch config.
        act: PaasConfig() is called.
        assert: config.opensearch exists with identical value.
        """
        config = PaasConfig.model_validate(
            {"relations": {"opensearch": {"extra-user-roles": "admin"}}},
            context={"relation_interfaces": {"opensearch": "opensearch_client"}},
        )

        opensearch_config = config.get_relation_config("opensearch", OpenSearchConfig)
        assert opensearch_config is not None
        assert opensearch_config.extra_user_roles == "admin"

    def test_metrics_endpoint_uses_framework_defaults_when_omitted(self):
        """Test that omitted metrics fields preserve framework defaults."""
        config = PaasConfig()

        assert config.metrics_endpoint(default_port=8080, default_path="/metrics") == (
            8080,
            "/metrics",
        )

    def test_metrics_endpoint_uses_explicit_fields(self):
        """Test that top-level metrics fields override framework defaults."""
        config = PaasConfig.model_validate(
            {"metrics-port": 9090, "metrics-path": "/custom-metrics"}
        )

        assert config.metrics_endpoint(default_port=8080, default_path="/metrics") == (
            9090,
            "/custom-metrics",
        )

    def test_metrics_endpoint_resolves_fields_independently(self):
        """Test that each omitted metrics field retains its framework default."""
        config = PaasConfig.model_validate({"metrics-path": "/custom-metrics"})

        assert config.metrics_endpoint(default_port=8080, default_path="/metrics") == (
            8080,
            "/custom-metrics",
        )

    def test_application_port_uses_framework_default_when_omitted(self):
        """Test that an omitted port preserves the framework application default."""
        assert PaasConfig().application_port(default_port=8000) == 8000

    def test_application_port_uses_explicit_override(self):
        """Test that an explicit port overrides the framework application default."""
        assert PaasConfig(port=9090).application_port(default_port=8000) == 9090

    def test_valid_logging_format_json(self):
        """Test that framework_logging_format='json' is accepted and coerced to LoggingFormat."""
        config = PaasConfig(framework_logging_format="json")
        assert config.framework_logging_format == LoggingFormat.JSON

    def test_invalid_logging_format_rejected(self):
        """Test that an unsupported logging format value is rejected."""
        with pytest.raises(ValidationError) as exc_info:
            PaasConfig(framework_logging_format="xml")
        assert exc_info.value.errors()

    def test_frameworks_supporting_json_logging(self):
        """Test that flask, django, and fastapi are in FRAMEWORKS_SUPPORTING_LOGGING_FORMAT."""
        supported = FRAMEWORKS_SUPPORTING_LOGGING_FORMAT[LoggingFormat.JSON]
        assert "fastapi" in supported
        assert "flask" in supported
        assert "django" in supported

    def test_extra_fields_forbidden(self):
        """Test that extra fields are not allowed."""
        with pytest.raises(ValidationError) as exc_info:
            PaasConfig(unknown_field="value")
        errors = exc_info.value.errors()
        assert any("extra" in str(error["type"]).lower() for error in errors)

    @pytest.mark.parametrize("field", ["port", "metrics-port"])
    @pytest.mark.parametrize("value", [None, 0, 65536])
    def test_invalid_port_rejected(self, field, value):
        """Test that ports must be valid TCP port numbers."""
        with pytest.raises(ValidationError):
            PaasConfig.model_validate({field: value})

    @pytest.mark.parametrize("path", ["", "metrics", "/metrics?format=json"])
    def test_metrics_path_accepts_string(self, path):
        """Test that runtime metrics path validation accepts string values."""
        assert PaasConfig.model_validate({"metrics-path": path}).metrics_path == path


class TestConfigOptions:
    """Tests for mapping schema and charm-metadata validation."""

    @pytest.mark.parametrize("destination", ["", "A=B", "A\0B"])
    def test_invalid_destinations(self, destination):
        """Reject destinations that cannot represent environment variable names."""
        with pytest.raises(ValidationError, match="Invalid environment variable name") as exc:
            ConfigOptions(options={"option": {"env-var": destination}})
        message = str(exc.value)
        assert "paas-config.yaml" in message
        assert "non-empty" in message
        assert "'='" in message and "NUL" in message

    def test_duplicate_destinations(self):
        """Reject duplicate destinations across scalar and secret sources."""
        with pytest.raises(ValidationError, match="mapped from both"):
            ConfigOptions(
                options={
                    "one": {"env-var": "TARGET"},
                    "secret": {"secret-env-vars": {"key": "TARGET"}},
                }
            )

    @pytest.mark.parametrize(
        "mapping, options, unsupported, diagnostic",
        [
            pytest.param(
                {"unknown": {"env-var": "TARGET"}},
                {},
                set(),
                "unknown charm configuration option 'unknown'",
                id="unknown-option",
            ),
            pytest.param(
                {"owned": {"env-var": "TARGET"}},
                {"owned": {"type": "string"}},
                {"owned"},
                "no configuration-derived environment output",
                id="unsupported-output",
            ),
            pytest.param(
                {"secret": {"env-var": "TARGET"}},
                {"secret": {"type": "secret"}},
                set(),
                "must use 'secret-env-vars'",
                id="secret-as-scalar",
            ),
            pytest.param(
                {"scalar": {"secret-env-vars": {"key": "TARGET"}}},
                {"scalar": {"type": "string"}},
                set(),
                "must use 'env-var'",
                id="scalar-as-secret",
            ),
            pytest.param(
                {"foo_bar": {"env-var": "TARGET"}},
                {"foo-bar": {"type": "string"}, "foo_bar": {"type": "string"}},
                set(),
                "'foo_bar' and 'foo-bar': hyphens and underscores",
                id="ambiguous-options",
            ),
        ],
    )
    def test_invalid_sources(self, mapping, options, unsupported, diagnostic):
        """Identify the actual reason that a declared mapping source is invalid."""
        with pytest.raises(PaasConfigError, match=diagnostic):
            ConfigOptions(options=mapping).validate_sources(options, unsupported)

    def test_valid_sources(self):
        """Validate mappings using declared types rather than current option values."""
        ConfigOptions(
            options={
                "scalar": {"env-var": "TARGET"},
                "secret": {"secret-env-vars": {"name": "NAME"}},
            }
        ).validate_sources({"scalar": {"type": "string"}, "secret": {"type": "secret"}}, set())

    @pytest.mark.parametrize(
        "config",
        [
            pytest.param({"unknown": {}}, id="unknown-section-field"),
            pytest.param({"options": {"option": "TARGET"}}, id="non-object-mapping"),
            pytest.param({"options": {"option": {}}}, id="missing-mapping-field"),
            pytest.param({"options": {"option": {"env-var": 123}}}, id="non-string-scalar-name"),
            pytest.param(
                {"options": {"secret": {"secret-env-vars": {"key": None}}}},
                id="non-string-secret-name",
            ),
            pytest.param(
                {
                    "options": {
                        "option": {"env-var": "TARGET", "secret-env-vars": {"key": "OTHER"}}
                    }
                },
                id="both-mapping-fields",
            ),
            pytest.param(
                {"options": {"option": {"env-var": "TARGET", "value-format": "json"}}},
                id="unknown-mapping-field",
            ),
        ],
    )
    def test_invalid_schema(self, config):
        """Require exactly one typed mapping field and reject unknown fields."""
        with pytest.raises(ValidationError):
            PaasConfig(config=config)


class TestReadPaasConfig:
    """Tests for read_paas_config function."""

    def test_missing_file_returns_empty_config(self, tmp_path):
        """Test that missing config file returns empty PaasConfig."""
        config = read_paas_config({}, tmp_path)
        assert config == PaasConfig()
        assert config.prometheus is None

    def test_valid_config_file(self, tmp_path):
        """Test reading a valid config file."""
        config_path = tmp_path / CONFIG_FILE_NAME
        config_data = {"prometheus": {"scrape_configs": []}}
        with config_path.open("w", encoding="utf-8") as f:
            yaml.dump(config_data, f)

        config = read_paas_config({}, tmp_path)
        assert config.prometheus is not None
        prometheus = typing.cast(PrometheusConfig, config.prometheus)
        assert prometheus.scrape_configs == []

    def test_empty_file_returns_empty_config(self, tmp_path):
        """Test that empty config file returns empty PaasConfig."""
        config_path = tmp_path / CONFIG_FILE_NAME
        config_path.touch()

        config = read_paas_config({}, tmp_path)
        assert config == PaasConfig()
        assert config.prometheus is None

    def test_file_with_only_whitespace_returns_empty_config(self, tmp_path):
        """Test that file with only whitespace returns empty PaasConfig."""
        config_path = tmp_path / CONFIG_FILE_NAME
        with config_path.open("w", encoding="utf-8") as f:
            f.write("   \n\n   \n")

        config = read_paas_config({}, tmp_path)
        assert config == PaasConfig()
        assert config.prometheus is None

    def test_invalid_yaml_raises_error(self, tmp_path):
        """Test that invalid YAML raises PaasConfigError."""
        config_path = tmp_path / CONFIG_FILE_NAME
        with config_path.open("w", encoding="utf-8") as f:
            f.write("version: 1\n  invalid: yaml: content")

        with pytest.raises(PaasConfigError) as exc_info:
            read_paas_config({}, tmp_path)
        assert "Invalid YAML" in str(exc_info.value)

    def test_invalid_schema_raises_error(self, tmp_path):
        """Test that schema validation error raises PaasConfigError."""
        config_path = tmp_path / CONFIG_FILE_NAME
        config_data = {"unknown_key": "value"}
        with config_path.open("w", encoding="utf-8") as f:
            yaml.dump(config_data, f)

        with pytest.raises(PaasConfigError) as exc_info:
            read_paas_config({}, tmp_path)
        assert "Invalid" in str(exc_info.value)

    @pytest.mark.parametrize(
        "content, expected_path, incorrect_name",
        [
            (
                "config:\n  options:\n    foo_bar:\n      env-var: 123\n",
                "config.options.foo_bar",
                "foo-bar",
            ),
            (
                "config:\n  options:\n    credentials:\n      secret-env-vars:\n        api_key: 123\n",
                "api_key",
                "api-key",
            ),
        ],
    )
    def test_mapping_diagnostic_preserves_source_names(
        self, tmp_path, caplog, content, expected_path, incorrect_name
    ):
        """Preserve exact option names and secret content keys in schema diagnostics."""
        (tmp_path / CONFIG_FILE_NAME).write_text(content)
        with pytest.raises(PaasConfigError) as exc:
            read_paas_config({}, tmp_path)
        assert expected_path in str(exc.value)
        assert expected_path in caplog.text
        assert incorrect_name not in str(exc.value)
        assert incorrect_name not in caplog.text

    def test_file_read_error_raises_error(self, tmp_path):
        """Test that file read error raises PaasConfigError."""
        config_path = tmp_path / CONFIG_FILE_NAME
        config_path.touch(mode=0o000)

        try:
            with pytest.raises(PaasConfigError) as exc_info:
                read_paas_config({}, tmp_path)
            assert "Failed to read" in str(exc_info.value)
        finally:
            config_path.chmod(0o644)

    def test_default_charm_root_uses_cwd(self):
        """Test that None charm_root uses current working directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = pathlib.Path(tmpdir)
            config_path = tmp_path / CONFIG_FILE_NAME
            config_data = {"prometheus": {"scrape_configs": []}}
            with config_path.open("w", encoding="utf-8") as f:
                yaml.dump(config_data, f)

            with patch("pathlib.Path.cwd", return_value=tmp_path):
                config = read_paas_config({})
                assert config.prometheus is not None

    def test_config_with_all_fields(self, tmp_path):
        """Test reading a config file with all supported fields."""
        config_path = tmp_path / CONFIG_FILE_NAME
        config_data = {
            "metrics-port": 9090,
            "metrics-path": "/custom-metrics",
            "prometheus": {
                "scrape_configs": [
                    {
                        "job_name": "job1",
                        "metrics_path": "/metrics",
                        "static_configs": [{"targets": ["*:8080"]}],
                    }
                ]
            },
            "relations": {"opensearch": {"extra-user-roles": "admin"}},
        }
        with config_path.open("w", encoding="utf-8") as f:
            yaml.dump(config_data, f)

        config = read_paas_config({"opensearch": "opensearch_client"}, tmp_path)
        assert config.prometheus is not None
        assert config.relations is not None
        assert config.get_relation_config("opensearch", OpenSearchConfig) is not None
        assert config.metrics_port == 9090
        assert config.metrics_path == "/custom-metrics"

    def test_partial_config_uses_defaults_for_missing_keys(self, tmp_path):
        """Test that omitted keys retain sane generic defaults."""
        config_path = tmp_path / CONFIG_FILE_NAME
        config_path.write_text(
            "port: 9090\nmetrics-port: 9091\nmetrics-path: /custom-metrics\n",
            encoding="utf-8",
        )

        config = read_paas_config({}, tmp_path)

        assert config.model_fields_set == {"port", "metrics_port", "metrics_path"}
        assert config.port == 9090
        assert config.metrics_port == 9091
        assert config.metrics_path == "/custom-metrics"


class TestStaticConfig:
    """Tests for StaticConfig Pydantic model."""

    def test_valid_static_config_minimal(self):
        """Test valid minimal static config with only targets."""

        static_config = StaticConfig(targets=["*:8000"])
        assert static_config.targets == ["*:8000"]
        assert static_config.labels is None

    def test_valid_static_config_with_labels(self):
        """Test valid static config with targets and labels."""

        static_config = StaticConfig(
            targets=["localhost:9090", "*:8000"], labels={"env": "prod", "team": "platform"}
        )
        assert static_config.targets == ["localhost:9090", "*:8000"]
        assert static_config.labels == {"env": "prod", "team": "platform"}

    def test_missing_targets(self):
        """Test that targets field is required."""

        with pytest.raises(ValidationError) as exc_info:
            StaticConfig()
        errors = exc_info.value.errors()
        assert any(err["loc"] == ("targets",) for err in errors)

    def test_extra_field_forbidden(self):
        """Test that extra fields are forbidden."""

        with pytest.raises(ValidationError) as exc_info:
            StaticConfig(targets=["*:8000"], unknown_field="value")
        errors = exc_info.value.errors()
        assert any("extra" in str(err["type"]) for err in errors)

    def test_valid_scheduler_placeholder(self):
        """Test valid @scheduler placeholder with port."""
        static_config = StaticConfig(targets=["@scheduler:8081"])
        assert static_config.targets == ["@scheduler:8081"]

    def test_valid_scheduler_placeholder_mixed(self):
        """Test @scheduler placeholder mixed with other targets."""
        static_config = StaticConfig(targets=["*:8000", "@scheduler:8081", "localhost:9090"])
        assert static_config.targets == ["*:8000", "@scheduler:8081", "localhost:9090"]

    def test_invalid_scheduler_no_port(self):
        """Test @scheduler without port is rejected."""
        with pytest.raises(ValidationError) as exc_info:
            StaticConfig(targets=["@scheduler"])
        errors = exc_info.value.errors()
        assert any("must include port" in str(err["msg"]) for err in errors)

    def test_invalid_scheduler_non_numeric_port(self):
        """Test @scheduler with non-numeric port is rejected."""
        with pytest.raises(ValidationError) as exc_info:
            StaticConfig(targets=["@scheduler:abc"])
        errors = exc_info.value.errors()
        assert any("numeric" in str(err["msg"]) for err in errors)

    def test_invalid_scheduler_empty_port(self):
        """Test @scheduler with empty port is rejected."""
        with pytest.raises(ValidationError) as exc_info:
            StaticConfig(targets=["@scheduler:"])
        errors = exc_info.value.errors()
        assert any("numeric" in str(err["msg"]) for err in errors)


class TestScrapeConfig:
    """Tests for ScrapeConfig Pydantic model."""

    def test_valid_scrape_config_minimal(self):
        """Test valid minimal scrape config with defaults."""
        scrape_config = ScrapeConfig(
            job_name="my-job", static_configs=[StaticConfig(targets=["*:8000"])]
        )
        assert scrape_config.job_name == "my-job"
        assert scrape_config.metrics_path == "/metrics"
        assert len(scrape_config.static_configs) == 1
        assert scrape_config.static_configs[0].targets == ["*:8000"]

    def test_valid_scrape_config_custom_path(self):
        """Test valid scrape config with custom metrics path."""

        scrape_config = ScrapeConfig(
            job_name="custom-job",
            metrics_path="/custom/metrics",
            static_configs=[StaticConfig(targets=["localhost:9090"])],
        )
        assert scrape_config.job_name == "custom-job"
        assert scrape_config.metrics_path == "/custom/metrics"

    def test_valid_scrape_config_relative_path(self):
        """Test scrape config metrics path does not require a leading slash."""

        scrape_config = ScrapeConfig(
            job_name="relative-job",
            metrics_path="custom/metrics",
            static_configs=[StaticConfig(targets=["localhost:9090"])],
        )
        assert scrape_config.metrics_path == "custom/metrics"

    def test_valid_scrape_config_empty_path(self):
        """Test scrape config metrics path allows an empty string."""

        scrape_config = ScrapeConfig(
            job_name="empty-path-job",
            metrics_path="",
            static_configs=[StaticConfig(targets=["localhost:9090"])],
        )
        assert scrape_config.metrics_path == ""

    def test_valid_scrape_config_multiple_static_configs(self):
        """Test valid scrape config with multiple static configs."""

        scrape_config = ScrapeConfig(
            job_name="multi-target",
            static_configs=[
                StaticConfig(targets=["*:8000"], labels={"type": "workload"}),
                StaticConfig(targets=["localhost:9090"], labels={"type": "exporter"}),
            ],
        )
        assert scrape_config.job_name == "multi-target"
        assert len(scrape_config.static_configs) == 2

    def test_missing_job_name(self):
        """Test that job_name field is required."""

        with pytest.raises(ValidationError) as exc_info:
            ScrapeConfig(static_configs=[StaticConfig(targets=["*:8000"])])
        errors = exc_info.value.errors()
        assert any(err["loc"] == ("job_name",) for err in errors)

    def test_missing_static_configs(self):
        """Test that static_configs field is required."""

        with pytest.raises(ValidationError) as exc_info:
            ScrapeConfig(job_name="test")
        errors = exc_info.value.errors()
        assert any(err["loc"] == ("static_configs",) for err in errors)

    def test_extra_field_forbidden(self):
        """Test that extra fields are forbidden."""

        with pytest.raises(ValidationError) as exc_info:
            ScrapeConfig(
                job_name="test",
                static_configs=[StaticConfig(targets=["*:8000"])],
                scrape_interval="30s",  # Not supported
            )
        errors = exc_info.value.errors()
        assert any("extra" in str(err["type"]) for err in errors)


class TestPrometheusConfig:
    """Tests for PrometheusConfig Pydantic model."""

    def test_valid_prometheus_config_empty(self):
        """Test valid prometheus config with no scrape configs."""

        prom_config = PrometheusConfig()
        assert prom_config.scrape_configs is None

    def test_valid_prometheus_config_with_scrape_configs(self):
        """Test valid prometheus config with scrape configs."""

        prom_config = PrometheusConfig(
            scrape_configs=[
                ScrapeConfig(job_name="job1", static_configs=[StaticConfig(targets=["*:8000"])])
            ]
        )
        assert prom_config.scrape_configs is not None
        assert len(prom_config.scrape_configs) == 1
        assert prom_config.scrape_configs[0].job_name == "job1"

    def test_valid_prometheus_config_multiple_jobs(self):
        """Test valid prometheus config with multiple jobs."""

        prom_config = PrometheusConfig(
            scrape_configs=[
                ScrapeConfig(
                    job_name="job1",
                    metrics_path="/metrics",
                    static_configs=[StaticConfig(targets=["*:8000"])],
                ),
                ScrapeConfig(
                    job_name="job2",
                    metrics_path="/other_metrics",
                    static_configs=[StaticConfig(targets=["localhost:9090"])],
                ),
            ]
        )
        assert len(prom_config.scrape_configs) == 2
        assert prom_config.scrape_configs[0].job_name == "job1"
        assert prom_config.scrape_configs[1].job_name == "job2"

    def test_extra_field_forbidden(self):
        """Test that extra fields are forbidden."""

        with pytest.raises(ValidationError) as exc_info:
            PrometheusConfig(global_config={"scrape_interval": "15s"})
        errors = exc_info.value.errors()
        assert any("extra" in str(err["type"]) for err in errors)

    def test_duplicate_job_names_rejected(self):
        """Test that duplicate job_names are rejected."""

        with pytest.raises(ValidationError) as exc_info:
            PrometheusConfig(
                scrape_configs=[
                    ScrapeConfig(
                        job_name="workload-metrics",
                        static_configs=[StaticConfig(targets=["*:8000"])],
                    ),
                    ScrapeConfig(
                        job_name="workload-metrics",
                        static_configs=[StaticConfig(targets=["*:9000"])],
                    ),
                ]
            )
        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert "workload-metrics" in str(errors[0]["ctx"]["error"])
        assert "Duplicate job_name" in str(errors[0]["ctx"]["error"])

    def test_multiple_duplicate_job_names(self):
        """Test that multiple duplicates are all reported."""

        with pytest.raises(ValidationError) as exc_info:
            PrometheusConfig(
                scrape_configs=[
                    ScrapeConfig(
                        job_name="job1", static_configs=[StaticConfig(targets=["*:8000"])]
                    ),
                    ScrapeConfig(
                        job_name="job2", static_configs=[StaticConfig(targets=["*:8001"])]
                    ),
                    ScrapeConfig(
                        job_name="job1", static_configs=[StaticConfig(targets=["*:8002"])]
                    ),
                    ScrapeConfig(
                        job_name="job2", static_configs=[StaticConfig(targets=["*:8003"])]
                    ),
                ]
            )
        errors = exc_info.value.errors()
        assert len(errors) == 1
        error_msg = str(errors[0]["ctx"]["error"])
        assert "job1" in error_msg
        assert "job2" in error_msg

    def test_unique_job_names_accepted(self):
        """Test that unique job_names are accepted."""

        prom_config = PrometheusConfig(
            scrape_configs=[
                ScrapeConfig(job_name="job1", static_configs=[StaticConfig(targets=["*:8000"])]),
                ScrapeConfig(job_name="job2", static_configs=[StaticConfig(targets=["*:8001"])]),
                ScrapeConfig(job_name="job3", static_configs=[StaticConfig(targets=["*:8002"])]),
            ]
        )
        assert len(prom_config.scrape_configs) == 3

    def test_single_job_no_duplicate(self):
        """Test that a single job cannot be a duplicate."""

        prom_config = PrometheusConfig(
            scrape_configs=[
                ScrapeConfig(
                    job_name="only-job", static_configs=[StaticConfig(targets=["*:8000"])]
                )
            ]
        )
        assert len(prom_config.scrape_configs) == 1

    def test_empty_scrape_configs_no_validation(self):
        """Test that empty scrape_configs doesn't trigger validation."""

        prom_config = PrometheusConfig(scrape_configs=[])
        assert prom_config.scrape_configs == []


class TestOpenSearchConfig:
    """Tests for OpenSearchConfig Pydantic model."""

    def test_valid_config(self):
        """
        arrange: a valid config of opensearch relation.
        act: when OpenSearchConfig object is built.
        assert: it returns an OpenSearchConfig object with identical attributes.
        """
        config = OpenSearchConfig.model_validate({"extra-user-roles": "admin"})

        assert config.extra_user_roles == "admin"

    @pytest.mark.parametrize(
        "config, error_locations",
        [
            pytest.param(
                {"extra-user-roles": "default"},
                {("extra-user-roles",)},
                id="non admin role",
            ),
            pytest.param({"extra-user-roles": ""}, {("extra-user-roles",)}, id="empty role"),
            pytest.param({}, {("extra-user-roles",)}, id="no role"),
            pytest.param(
                {"extra-user-role": "admin"},
                {("extra-user-roles",), ("extra-user-role",)},
                id="misspelled key",
            ),
            pytest.param(
                {"extra-user-roles": "admin", "index": "test-index"},
                {("index",)},
                id="index is not accepted",
            ),
        ],
    )
    def test_invalid_config(self, config, error_locations):
        """
        arrange: an invalid config of opensearch relation.
        act: when OpenSearchConfig object is built.
        assert: it raises ValidationError for the invalid keys only.
        """
        with pytest.raises(ValidationError) as exc_info:
            OpenSearchConfig.model_validate(config)

        assert {error["loc"] for error in exc_info.value.errors()} == error_locations


CHARM_STATE_PAAS_CONFIG_TEST_PARAMS = [
    pytest.param(
        FlaskCharm,
        "flask",
        "flask",
        "flask",
        {
            "FLASK_BASE_URL": "http://flask-k8s.test-model:8081",
            "FLASK_METRICS_PATH": "/alternative_metrics",
            "FLASK_METRICS_PORT": "8082",
        },
        id="flask",
    ),
    pytest.param(
        DjangoCharm,
        "django",
        "django",
        "django",
        {
            "DJANGO_BASE_URL": "http://django-k8s.test-model:8081",
            "DJANGO_METRICS_PATH": "/alternative_metrics",
            "DJANGO_METRICS_PORT": "8082",
        },
        id="django",
    ),
    pytest.param(
        FastAPICharm,
        "fastapi",
        "fastapi",
        "fastapi",
        {
            "UVICORN_PORT": "8081",
            "METRICS_PATH": "/alternative_metrics",
            "METRICS_PORT": "8082",
        },
        id="fastapi",
    ),
    pytest.param(
        ExpressJSCharm,
        "expressjs",
        "expressjs",
        "expressjs",
        {"PORT": "8081", "METRICS_PATH": "/alternative_metrics", "METRICS_PORT": "8082"},
        id="expressjs",
    ),
    pytest.param(
        GoCharm,
        "go",
        "go",
        "go",
        {"PORT": "8081", "METRICS_PATH": "/alternative_metrics", "METRICS_PORT": "8082"},
        id="go",
    ),
    pytest.param(
        SpringBootCharm,
        "springboot",
        "spring_boot",
        "spring-boot",
        {
            "SERVER_PORT": "8081",
            "management.server.port": "8082",
            "management.endpoints.web.base-path": "/",
            "management.endpoints.web.path-mapping.prometheus": "alternative_metrics",
        },
        id="springboot",
    ),
]


@pytest.mark.parametrize(
    "charm, example, framework, service, expected_env",
    CHARM_STATE_PAAS_CONFIG_TEST_PARAMS,
)
def test_charm_state_paas_config(
    request,
    modify_paas_config,
    context_factory,
    charm: type,
    example: str,
    framework: str,
    service: str,
    expected_env: dict,
) -> None:
    """
    arrange: none
    act: set charm configurations.
    assert: charm_config in the charm state should reflect changes in charm configurations.
    """

    paas_config = modify_paas_config(example, 8081, 8082, "/alternative_metrics")
    base_state = request.getfixturevalue(f"{framework}_base_state")
    base_state["relations"].append(
        testing.Relation(endpoint="metrics-endpoint", interface="prometheus-k8s")
    )
    base_state["leader"] = True
    ctx = context_factory(charm, paas_config=paas_config)
    state = testing.State(**base_state)

    out = ctx.run(ctx.on.config_changed(), state)

    plan = list(out.containers)[0].plan
    service = plan.services[service]
    for key, value in expected_env.items():
        assert service.environment.get(key) == value
    if framework == "spring_boot":
        assert "APP_METRICS_PORT" not in service.environment

    metrics_relation = out.get_relations("metrics-endpoint")[0]
    scrape_jobs = json.loads(metrics_relation.local_app_data["scrape_jobs"])
    assert scrape_jobs[0]["metrics_path"] == "/alternative_metrics"
    assert scrape_jobs[0]["static_configs"] == [{"targets": ["*:8082"]}]
    assert all(job.get("job_name") != "app" for job in scrape_jobs)


@pytest.mark.parametrize(
    "paas_config, expected_port",
    [
        pytest.param(PaasConfig(), "8080", id="missing-file"),
        pytest.param(PaasConfig(port=9090), "9090", id="partial-file"),
    ],
)
def test_springboot_uses_framework_defaults_for_missing_paas_config_keys(
    request, context_factory, paas_config: PaasConfig, expected_port: str
) -> None:
    """Test that omitted paas-config keys preserve Spring Boot defaults."""
    base_state = request.getfixturevalue("spring_boot_base_state")
    ctx = context_factory(SpringBootCharm, paas_config=paas_config)
    out = ctx.run(ctx.on.config_changed(), testing.State(**base_state))

    environment = list(out.containers)[0].plan.services["spring-boot"].environment
    assert environment["SERVER_PORT"] == expected_port
    assert environment["management.endpoints.web.exposure.include"] == "prometheus"
    assert environment["management.server.port"] == "8080"
    assert environment["management.endpoints.web.base-path"] == "/actuator"
    assert environment["management.endpoints.web.path-mapping.prometheus"] == "prometheus"


@pytest.mark.parametrize(
    "charm, state_fixture, service, app_port_var, metrics_port_var",
    [
        pytest.param(
            FastAPICharm, "fastapi_base_state", "fastapi", "UVICORN_PORT", "8000", id="fastapi"
        ),
        pytest.param(
            ExpressJSCharm, "expressjs_base_state", "expressjs", "PORT", "9464", id="expressjs"
        ),
        pytest.param(GoCharm, "go_base_state", "go", "PORT", "8080", id="go"),
    ],
)
def test_application_port_override_preserves_default_metrics_endpoint(
    request,
    context_factory,
    charm: type,
    state_fixture: str,
    service: str,
    app_port_var: str,
    metrics_port_var: str,
) -> None:
    """Test that changing only the application port does not move the metrics endpoint."""
    base_state = request.getfixturevalue(state_fixture)
    ctx = context_factory(charm, paas_config=PaasConfig(port=9090))
    out = ctx.run(ctx.on.config_changed(), testing.State(**base_state))

    environment = list(out.containers)[0].plan.services[service].environment
    assert environment[app_port_var] == "9090"
    assert environment["METRICS_PORT"] == metrics_port_var
    assert environment["METRICS_PATH"] == "/metrics"


@pytest.mark.parametrize(
    "charm, state_fixture, service, expected_metrics",
    [
        pytest.param(
            FlaskCharm,
            "flask_base_state",
            "flask",
            {"FLASK_METRICS_PORT": "9102", "FLASK_METRICS_PATH": "/metrics"},
            id="flask",
        ),
        pytest.param(
            DjangoCharm,
            "django_base_state",
            "django",
            {"DJANGO_METRICS_PORT": "9102", "DJANGO_METRICS_PATH": "/metrics"},
            id="django",
        ),
        pytest.param(
            FastAPICharm,
            "fastapi_base_state",
            "fastapi",
            {"METRICS_PORT": "8000", "METRICS_PATH": "/metrics"},
            id="fastapi",
        ),
        pytest.param(
            ExpressJSCharm,
            "expressjs_base_state",
            "expressjs",
            {"METRICS_PORT": "9464", "METRICS_PATH": "/metrics"},
            id="expressjs",
        ),
        pytest.param(
            GoCharm,
            "go_base_state",
            "go",
            {"METRICS_PORT": "8080", "METRICS_PATH": "/metrics"},
            id="go",
        ),
        pytest.param(
            SpringBootCharm,
            "spring_boot_base_state",
            "spring-boot",
            {
                "management.server.port": "8080",
                "management.endpoints.web.base-path": "/actuator",
                "management.endpoints.web.path-mapping.prometheus": "prometheus",
            },
            id="springboot",
        ),
    ],
)
def test_prometheus_jobs_do_not_configure_workload_metrics(
    request,
    context_factory,
    charm: type,
    state_fixture: str,
    service: str,
    expected_metrics: dict[str, str],
) -> None:
    """Test that explicit scrape jobs do not alter the workload metrics endpoint."""
    base_state = request.getfixturevalue(state_fixture)
    base_state["relations"].append(
        testing.Relation(endpoint="metrics-endpoint", interface="prometheus-k8s")
    )
    base_state["leader"] = True
    paas_config = PaasConfig(
        prometheus={
            "scrape_configs": [
                {
                    "job_name": "scrape-only",
                    "metrics_path": "/scrape-only",
                    "static_configs": [{"targets": ["*:9999"]}],
                }
            ]
        }
    )

    ctx = context_factory(charm, paas_config=paas_config)
    out = ctx.run(ctx.on.config_changed(), testing.State(**base_state))

    environment = list(out.containers)[0].plan.services[service].environment
    assert {key: environment[key] for key in expected_metrics} == expected_metrics
    scrape_jobs = json.loads(
        out.get_relations("metrics-endpoint")[0].local_app_data["scrape_jobs"]
    )
    expected_port, expected_path = {
        "flask": ("9102", "/metrics"),
        "django": ("9102", "/metrics"),
        "fastapi": ("8000", "/metrics"),
        "expressjs": ("9464", "/metrics"),
        "go": ("8080", "/metrics"),
        "spring-boot": ("8080", "/actuator/prometheus"),
    }[service]
    assert scrape_jobs[0]["metrics_path"] == expected_path
    assert scrape_jobs[0]["static_configs"] == [{"targets": [f"*:{expected_port}"]}]
    assert scrape_jobs[1]["job_name"] == "scrape-only"
    assert scrape_jobs[1]["metrics_path"] == "/scrape-only"
    assert scrape_jobs[1]["static_configs"] == [{"targets": ["*:9999"]}]


def test_no_explicit_jobs_publish_framework_job(request, context_factory) -> None:
    """Test that an empty scrape configuration publishes the framework endpoint."""
    base_state = request.getfixturevalue("fastapi_base_state")
    base_state["relations"].append(
        testing.Relation(endpoint="metrics-endpoint", interface="prometheus-k8s")
    )
    base_state["leader"] = True

    ctx = context_factory(FastAPICharm, paas_config=PaasConfig())
    out = ctx.run(ctx.on.config_changed(), testing.State(**base_state))

    metrics_relation = out.get_relations("metrics-endpoint")[0]
    assert json.loads(metrics_relation.local_app_data["scrape_jobs"]) == [
        {"metrics_path": "/metrics", "static_configs": [{"targets": ["*:8000"]}]}
    ]
    assert metrics_relation.local_unit_data["prometheus_scrape_unit_address"]


@pytest.fixture(name="modify_paas_config")
def modify_paas_config_fixture():
    """Build a modified PaasConfig from a framework's real configuration file."""

    def _modify(framework: str, port: int, metrics_port: int, metrics_path: str) -> PaasConfig:
        charm_dir = PROJECT_ROOT / f"examples/{framework}/charm"
        charmcraft = yaml.safe_load((charm_dir / "charmcraft.yaml").read_text(encoding="utf-8"))
        relation_interfaces = {
            endpoint: meta["interface"]
            for endpoint, meta in charmcraft.get("requires", {}).items()
        }
        config = yaml.safe_load((charm_dir / CONFIG_FILE_NAME).read_text(encoding="utf-8"))
        config["port"] = port
        config["metrics-port"] = metrics_port
        config["metrics-path"] = metrics_path
        return PaasConfig.model_validate(
            config, context={"relation_interfaces": relation_interfaces}
        )

    return _modify


@pytest.mark.parametrize(
    "charm, state_fixture, service, option, port_var, default_port",
    [
        pytest.param(
            FastAPICharm,
            "fastapi_base_state",
            "fastapi",
            "webserver-port",
            "UVICORN_PORT",
            "8000",
            id="fastapi",
        ),
        pytest.param(
            SpringBootCharm,
            "spring_boot_base_state",
            "spring-boot",
            "app-port",
            "SERVER_PORT",
            "8080",
            id="springboot",
        ),
        pytest.param(GoCharm, "go_base_state", "go", "port", "PORT", "8080", id="go"),
        pytest.param(
            ExpressJSCharm,
            "expressjs_base_state",
            "expressjs",
            "port",
            "PORT",
            "8080",
            id="expressjs",
        ),
    ],
)
def test_application_port_ignores_charm_config_option(
    request, context_factory, charm, state_fixture, service, option, port_var, default_port
):
    """Test that the application port is only configured through paas-config.yaml."""
    base_state = request.getfixturevalue(state_fixture)
    ctx = context_factory(
        charm,
        paas_config=PaasConfig(),
        config_options={option: {"type": "int", "default": 7777}},
    )
    out = ctx.run(ctx.on.config_changed(), testing.State(**base_state))

    environment = list(out.containers)[0].plan.services[service].environment
    assert environment[port_var] == default_port


@pytest.mark.parametrize(
    "charm, state_fixture",
    [
        pytest.param(FastAPICharm, "fastapi_base_state", id="fastapi"),
        pytest.param(SpringBootCharm, "spring_boot_base_state", id="springboot"),
        pytest.param(GoCharm, "go_base_state", id="go"),
        pytest.param(ExpressJSCharm, "expressjs_base_state", id="expressjs"),
    ],
)
def test_state_dir_is_unified(request, context_factory, charm, state_fixture):
    """Test that all frameworks store charm state in /tmp/paas-charm."""
    base_state = request.getfixturevalue(state_fixture)
    ctx = context_factory(charm)
    with ctx(ctx.on.config_changed(), testing.State(**base_state)) as manager:
        assert str(manager.charm._workload_config.state_dir) == "/tmp/paas-charm"
