# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for the internal built-in relation classes."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from charmlibs.interfaces.openfga import OpenfgaProviderAppData
from charmlibs.interfaces.smtp import SecretError, SmtpRelationData
from charms.squid_forward_proxy.v0.http_proxy import ProxyConfig
from pydantic import ValidationError

from paas_charm.databases import (
    DatabaseRelation,
    PaaSDatabaseRelationData,
    PaaSDatabaseRequires,
    database_relation_classes,
)
from paas_charm.exceptions import InvalidRelationDataError, RelationDataError
from paas_charm.http_proxy import HttpProxyRelation, HttpProxyRelationDataError
from paas_charm.openfga import OpenfgaRelation
from paas_charm.rabbitmq import (
    InvalidRabbitMQRelationDataError,
    PaaSRabbitMQRelationData,
    RabbitMQRelation,
)
from paas_charm.s3 import InvalidS3RelationDataError, S3Relation
from paas_charm.saml import InvalidSAMLRelationDataError, SamlRelation
from paas_charm.smtp import InvalidSmtpRelationDataError, SmtpRelation
from paas_charm.tracing import InvalidTracingRelationDataError, TracingRelation
from paas_charm.valkey import (
    InvalidValkeyRelationDataError,
    ValkeyMultipleRelationsNotSupportedError,
    ValkeyRelation,
    ValkeyTLSNotSupportedError,
)


def _make_relation(charm_mock, relation_class, relation_name, optional=True):
    """Build a builtin relation instance with minimal mocking.

    Args:
        charm_mock: A mock charm to parent the relation.
        relation_class: The builtin relation class to instantiate.
        relation_name: The endpoint name.
        optional: Whether the endpoint is optional in metadata.

    Returns:
        An instantiated relation with _required and _context set.
    """
    relation = relation_class.__new__(relation_class)
    relation.relation_name = relation_name
    relation._charm = charm_mock
    relation._context = MagicMock()
    relation._required = not optional
    relation._requirer = None
    return relation


def _make_database_relation(charm_mock, relation_class, relation_name, optional=True):
    """Build a database relation instance with a mocked requirer.

    Args:
        charm_mock: A mock charm to parent the relation.
        relation_class: The database relation class to instantiate.
        relation_name: The endpoint name.
        optional: Whether the endpoint is optional in metadata.

    Returns:
        An instantiated relation with the injected state and a mocked requirer.
    """
    relation = relation_class.__new__(relation_class)
    relation.relation_name = relation_name
    relation.interface_name = ""
    relation.database_name = relation_name
    relation._charm = charm_mock
    relation._context = MagicMock()
    relation._required = not optional
    relation._requirer = MagicMock()
    return relation


@pytest.mark.parametrize("optional", [True, False])
def test_valkey_relation_ensure_ready_with_data(optional):
    """
    arrange: A ValkeyRelation containing valkey data.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    charm_mock = MagicMock()
    relation = _make_relation(charm_mock, ValkeyRelation, "valkey", optional=optional)
    relation._requirer = MagicMock()
    assert relation.ensure_ready() is None
    relation._requirer.to_relation_data.assert_called_once_with()


@pytest.mark.parametrize("optional", [True, False])
def test_valkey_relation_not_ready_without_data(optional):
    """
    arrange: A configured ValkeyRelation with no Valkey data.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the Valkey endpoint.
    """
    charm_mock = MagicMock()
    relation = _make_relation(charm_mock, ValkeyRelation, "valkey", optional=optional)
    relation._requirer = MagicMock()
    relation._requirer.to_relation_data.return_value = None
    with pytest.raises(RelationDataError, match="Valkey relation data is not ready") as exc:
        relation.ensure_ready()
    assert exc.value.relation == "valkey"


def test_valkey_relation_ensure_ready_when_not_configured():
    """
    arrange: A ValkeyRelation without a configured requirer.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), ValkeyRelation, "valkey")
    assert relation.ensure_ready() is None


@pytest.mark.parametrize(
    "error_type",
    [
        InvalidValkeyRelationDataError,
        ValkeyMultipleRelationsNotSupportedError,
        ValkeyTLSNotSupportedError,
    ],
)
def test_valkey_relation_ensure_ready_wraps_invalid_data(error_type):
    """
    arrange: A ValkeyRelation whose requirer rejects invalid or unsupported data.
    act: Call ensure_ready.
    assert: RelationDataError preserves the original message, endpoint, and cause.
    """
    relation = _make_relation(MagicMock(), ValkeyRelation, "valkey")
    relation._requirer = MagicMock()
    error = error_type("Invalid Valkey data")
    relation._requirer.to_relation_data.side_effect = error
    with pytest.raises(RelationDataError, match="Invalid Valkey data") as exc:
        relation.ensure_ready()
    assert type(exc.value) is RelationDataError
    assert str(exc.value) == str(error)
    assert exc.value.relation == "valkey"
    assert exc.value.__cause__ is error


@pytest.mark.parametrize("optional", [True, False])
def test_s3_relation_ensure_ready_with_data(optional):
    """
    arrange: An S3Relation containing S3 data.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), S3Relation, "s3", optional=optional)
    relation._requirer = MagicMock()
    assert relation.ensure_ready() is None
    relation._requirer.to_relation_data.assert_called_once_with()


@pytest.mark.parametrize("optional", [True, False])
def test_s3_relation_not_ready_without_data(optional):
    """
    arrange: A configured S3Relation with no S3 data.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the S3 endpoint.
    """
    relation = _make_relation(MagicMock(), S3Relation, "s3", optional=optional)
    relation._requirer = MagicMock()
    relation._requirer.to_relation_data.return_value = None
    with pytest.raises(RelationDataError, match="S3 relation data is not ready") as exc:
        relation.ensure_ready()
    assert exc.value.relation == "s3"


def test_s3_relation_ensure_ready_when_not_configured():
    """
    arrange: An S3Relation without a configured requirer.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), S3Relation, "s3")
    assert relation.ensure_ready() is None


def test_s3_relation_ensure_ready_wraps_invalid_data():
    """
    arrange: An S3Relation whose requirer rejects invalid data.
    act: Call ensure_ready.
    assert: RelationDataError preserves the original message, endpoint, and cause.
    """
    relation = _make_relation(MagicMock(), S3Relation, "s3")
    relation._requirer = MagicMock()
    error = InvalidS3RelationDataError("Invalid S3 data")
    relation._requirer.to_relation_data.side_effect = error
    with pytest.raises(RelationDataError, match="Invalid S3 data") as exc:
        relation.ensure_ready()
    assert type(exc.value) is RelationDataError
    assert exc.value.relation == "s3"
    assert exc.value.__cause__ is error


@pytest.mark.parametrize("optional", [True, False])
def test_saml_relation_ensure_ready_with_data(optional):
    """
    arrange: A SamlRelation containing SAML data.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), SamlRelation, "saml", optional=optional)
    relation._requirer = MagicMock()
    assert relation.ensure_ready() is None
    relation._requirer.to_relation_data.assert_called_once_with()


@pytest.mark.parametrize("optional", [True, False])
def test_saml_relation_not_ready_without_data(optional):
    """
    arrange: A configured SamlRelation with no SAML data.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the SAML endpoint.
    """
    relation = _make_relation(MagicMock(), SamlRelation, "saml", optional=optional)
    relation._requirer = MagicMock()
    relation._requirer.to_relation_data.return_value = None
    with pytest.raises(RelationDataError, match="SAML relation data is not ready") as exc:
        relation.ensure_ready()
    assert exc.value.relation == "saml"


def test_saml_relation_ensure_ready_when_not_configured():
    """
    arrange: A SamlRelation without a configured requirer.
    act: Call ensure_ready and gen_environment.
    assert: ensure_ready returns None and no environment is generated.
    """
    relation = _make_relation(MagicMock(), SamlRelation, "saml")
    assert relation.ensure_ready() is None
    assert relation.gen_environment() == {}


def test_saml_relation_ensure_ready_wraps_invalid_data():
    """
    arrange: A SamlRelation whose requirer rejects invalid data.
    act: Call ensure_ready.
    assert: RelationDataError preserves the original message, endpoint, and cause.
    """
    relation = _make_relation(MagicMock(), SamlRelation, "saml")
    relation._requirer = MagicMock()
    error = InvalidSAMLRelationDataError("Invalid SAML data")
    relation._requirer.to_relation_data.side_effect = error
    with pytest.raises(RelationDataError, match="Invalid SAML data") as exc:
        relation.ensure_ready()
    assert type(exc.value) is RelationDataError
    assert exc.value.relation == "saml"
    assert exc.value.__cause__ is error


@pytest.mark.parametrize("optional", [True, False])
def test_smtp_relation_ensure_ready_with_data(optional):
    """
    arrange: A SmtpRelation containing SMTP data.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), SmtpRelation, "smtp", optional=optional)
    relation._requirer = MagicMock()
    assert relation.ensure_ready() is None
    relation._requirer.get_relation_data.assert_called_once_with()


@pytest.mark.parametrize("optional", [True, False])
def test_smtp_relation_not_ready_without_data(optional):
    """
    arrange: A configured SmtpRelation with no SMTP data.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the SMTP endpoint.
    """
    relation = _make_relation(MagicMock(), SmtpRelation, "smtp", optional=optional)
    relation._requirer = MagicMock()
    relation._requirer.get_relation_data.return_value = None
    with pytest.raises(RelationDataError, match="SMTP relation data is not ready") as exc:
        relation.ensure_ready()
    assert exc.value.relation == "smtp"


def test_smtp_relation_ensure_ready_when_not_configured():
    """
    arrange: A SmtpRelation without a configured requirer.
    act: Call ensure_ready and gen_environment.
    assert: ensure_ready returns None and no environment is generated.
    """
    relation = _make_relation(MagicMock(), SmtpRelation, "smtp")
    assert relation.ensure_ready() is None
    assert relation.gen_environment() == {}


def _smtp_validation_error() -> ValidationError:
    """Build a real SMTP ValidationError.

    Returns:
        The validation error raised for an invalid SMTP port.
    """
    try:
        SmtpRelationData(host="smtp.example.com", port="invalid")
    except ValidationError as exc:
        return exc
    raise AssertionError("SmtpRelationData accepted an invalid port")


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(_smtp_validation_error(), id="validation error"),
        pytest.param(SecretError("Could not consume secret"), id="secret error"),
        pytest.param(ValueError("recipients must decode to a list"), id="value error"),
        pytest.param(TypeError("recipients must be a string"), id="type error"),
    ],
)
def test_smtp_relation_ensure_ready_wraps_invalid_data(error):
    """
    arrange: A SmtpRelation whose requirer raises an error for invalid data.
    act: Call ensure_ready and gen_environment.
    assert: ensure_ready raises RelationDataError for the SMTP endpoint, chained to the
        invalid data error, and gen_environment returns no environment.
    """
    relation = _make_relation(MagicMock(), SmtpRelation, "smtp")
    relation._requirer = MagicMock()
    relation._requirer.get_relation_data.side_effect = error
    with pytest.raises(RelationDataError, match="(?i)invalid smtp") as exc:
        relation.ensure_ready()
    assert type(exc.value) is RelationDataError
    assert exc.value.relation == "smtp"
    assert isinstance(exc.value.__cause__, InvalidSmtpRelationDataError)
    assert exc.value.__cause__.__cause__ is error
    assert relation.get_relation_data() is None
    assert relation.gen_environment() == {}


@pytest.mark.parametrize("optional", [True, False])
def test_tracing_relation_ensure_ready_with_data(optional):
    """
    arrange: A TracingRelation containing tracing data.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), TracingRelation, "tracing", optional=optional)
    relation._requirer = MagicMock()
    assert relation.ensure_ready() is None
    relation._requirer.to_relation_data.assert_called_once_with()


@pytest.mark.parametrize("optional", [True, False])
def test_tracing_relation_not_ready_without_data(optional):
    """
    arrange: A configured TracingRelation with no tracing data.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the tracing endpoint.
    """
    relation = _make_relation(MagicMock(), TracingRelation, "tracing", optional=optional)
    relation._requirer = MagicMock()
    relation._requirer.to_relation_data.return_value = None
    with pytest.raises(RelationDataError, match="Tracing relation data is not ready") as exc:
        relation.ensure_ready()
    assert exc.value.relation == "tracing"


def test_tracing_relation_ensure_ready_when_not_configured():
    """
    arrange: A TracingRelation without a configured requirer.
    act: Call ensure_ready, is_ready and gen_environment.
    assert: ensure_ready returns None, is_ready is False, and no environment is generated.
    """
    relation = _make_relation(MagicMock(), TracingRelation, "tracing")
    assert relation.ensure_ready() is None
    assert relation.is_ready() is False
    assert relation.gen_environment() == {}


def test_tracing_relation_ensure_ready_wraps_invalid_data():
    """
    arrange: A TracingRelation whose requirer rejects invalid data.
    act: Call ensure_ready and gen_environment.
    assert: ensure_ready raises RelationDataError preserving the message, endpoint, and cause,
        while get_relation_data and gen_environment do not raise.
    """
    relation = _make_relation(MagicMock(), TracingRelation, "tracing")
    relation._requirer = MagicMock()
    error = InvalidTracingRelationDataError("Invalid tracing data")
    relation._requirer.to_relation_data.side_effect = error
    with pytest.raises(RelationDataError, match="Invalid tracing data") as exc:
        relation.ensure_ready()
    assert type(exc.value) is RelationDataError
    assert exc.value.relation == "tracing"
    assert exc.value.__cause__ is error
    assert relation.get_relation_data() is None
    assert relation.gen_environment() == {}


@pytest.mark.parametrize("optional", [True, False])
def test_openfga_relation_ensure_ready_with_data(optional):
    """
    arrange: An OpenfgaRelation containing OpenFGA store information.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), OpenfgaRelation, "openfga", optional=optional)
    relation._requirer = MagicMock()
    assert relation.ensure_ready() is None
    relation._requirer.get_store_info.assert_called_once_with()


@pytest.mark.parametrize("optional", [True, False])
def test_openfga_relation_not_ready_without_data(optional):
    """
    arrange: A configured OpenfgaRelation with no store information.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the OpenFGA endpoint.
    """
    relation = _make_relation(MagicMock(), OpenfgaRelation, "openfga", optional=optional)
    relation._requirer = MagicMock()
    relation._requirer.get_store_info.return_value = None
    with pytest.raises(RelationDataError, match="OpenFGA relation data is not ready") as exc:
        relation.ensure_ready()
    assert exc.value.relation == "openfga"


def test_openfga_relation_ensure_ready_when_not_configured():
    """
    arrange: An OpenfgaRelation without a configured requirer.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), OpenfgaRelation, "openfga")
    assert relation.ensure_ready() is None


@pytest.mark.parametrize(
    "relation_data, expected_env",
    [
        pytest.param(None, {}, id="No relation data"),
        pytest.param(
            OpenfgaProviderAppData.model_construct(
                store_id="test-store-id",
                token="test-token",
                grpc_api_url="localhost:8081",
                http_api_url="localhost:8080",
            ),
            {
                "FGA_STORE_ID": "test-store-id",
                "FGA_TOKEN": "test-token",
                "FGA_GRPC_API_URL": "localhost:8081",
                "FGA_HTTP_API_URL": "localhost:8080",
            },
            id="Minimum data",
        ),
        pytest.param(
            OpenfgaProviderAppData.model_construct(
                store_id="test-store-id",
                token="test-token",
                grpc_api_url="localhost:8081",
                http_api_url="localhost:8080",
                token_secret_id="secret:test-token-secret-id",
            ),
            {
                "FGA_STORE_ID": "test-store-id",
                "FGA_TOKEN": "test-token",
                "FGA_GRPC_API_URL": "localhost:8081",
                "FGA_HTTP_API_URL": "localhost:8080",
            },
            id="All OpenFGA data",
        ),
    ],
)
def test_openfga_relation_gen_environment(relation_data, expected_env):
    """
    arrange: An OpenfgaRelation whose requirer returns the given store information.
    act: Call gen_environment.
    assert: The expected environment variables are generated.
    """
    relation = _make_relation(MagicMock(), OpenfgaRelation, "openfga")
    relation._requirer = MagicMock()
    relation._requirer.get_store_info.return_value = relation_data
    assert relation.gen_environment() == expected_env


@pytest.mark.parametrize("optional", [True, False])
def test_rabbitmq_relation_ensure_ready_with_data(optional):
    """
    arrange: A RabbitMQRelation containing broker connection information.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), RabbitMQRelation, "rabbitmq", optional=optional)
    relation._requirer = MagicMock()
    assert relation.ensure_ready() is None
    relation._requirer.get_relation_data.assert_called_once_with()


@pytest.mark.parametrize("optional", [True, False])
def test_rabbitmq_relation_not_ready_without_data(optional):
    """
    arrange: A configured RabbitMQRelation with no broker connection information.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the RabbitMQ endpoint.
    """
    relation = _make_relation(MagicMock(), RabbitMQRelation, "rabbitmq", optional=optional)
    relation._requirer = MagicMock()
    relation._requirer.get_relation_data.return_value = None
    with pytest.raises(RelationDataError, match="RabbitMQ relation data is not ready") as exc:
        relation.ensure_ready()
    assert exc.value.relation == "rabbitmq"


def test_rabbitmq_relation_ensure_ready_when_not_configured():
    """
    arrange: A RabbitMQRelation without a configured requirer.
    act: Call ensure_ready and the environment and template helpers.
    assert: Returns None and empty mappings without raising an exception.
    """
    relation = _make_relation(MagicMock(), RabbitMQRelation, "rabbitmq")
    assert relation.ensure_ready() is None
    assert relation.get_relation_data() is None
    assert relation.gen_environment() == {}
    assert relation.template_fields() == {}


def test_rabbitmq_relation_ensure_ready_wraps_invalid_data():
    """
    arrange: A configured RabbitMQRelation whose requirer raises invalid relation data.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the RabbitMQ endpoint.
    """
    relation = _make_relation(MagicMock(), RabbitMQRelation, "rabbitmq")
    relation._requirer = MagicMock()
    error = InvalidRabbitMQRelationDataError("Invalid RabbitMQ relation data")
    relation._requirer.get_relation_data.side_effect = error
    with pytest.raises(RelationDataError, match="Invalid RabbitMQ relation data") as exc:
        relation.ensure_ready()
    assert type(exc.value) is RelationDataError
    assert exc.value.relation == "rabbitmq"
    assert exc.value.__cause__ is error


@pytest.mark.parametrize(
    "relation_data, expected_env",
    [
        pytest.param(None, {}, id="No relation data"),
        pytest.param(
            PaaSRabbitMQRelationData(
                vhost="/",
                port=5672,
                hostname="rabbitmq.example.com",
                username="flask-k8s",
                password="test-password",
                hostnames=["rabbitmq.example.com", "rabbitmq-1.example.com"],
            ),
            {
                "RABBITMQ_CONNECT_STRING": (
                    "amqp://flask-k8s:test-password@rabbitmq.example.com:5672/%2F"
                ),
                "RABBITMQ_CONNECT_STRINGS": (
                    "amqp://flask-k8s:test-password@rabbitmq.example.com:5672/%2F,"
                    "amqp://flask-k8s:test-password@rabbitmq-1.example.com:5672/%2F"
                ),
                "RABBITMQ_FRAGMENT": "",
                "RABBITMQ_HOSTNAME": "rabbitmq.example.com",
                "RABBITMQ_NETLOC": "flask-k8s:test-password@rabbitmq.example.com:5672",
                "RABBITMQ_PARAMS": "",
                "RABBITMQ_PASSWORD": "test-password",
                "RABBITMQ_PATH": "/%2F",
                "RABBITMQ_PORT": "5672",
                "RABBITMQ_QUERY": "",
                "RABBITMQ_SCHEME": "amqp",
                "RABBITMQ_USERNAME": "flask-k8s",
                "RABBITMQ_VHOST": "/",
            },
            id="Broker data",
        ),
        pytest.param(
            PaaSRabbitMQRelationData(
                vhost="",
                port=5672,
                hostname="rabbitmq.example.com",
                username="flask-k8s",
                password="test-password",
            ),
            {
                "RABBITMQ_CONNECT_STRING": "amqp://flask-k8s:test-password@rabbitmq.example.com:5672/",
                "RABBITMQ_FRAGMENT": "",
                "RABBITMQ_HOSTNAME": "rabbitmq.example.com",
                "RABBITMQ_NETLOC": "flask-k8s:test-password@rabbitmq.example.com:5672",
                "RABBITMQ_PARAMS": "",
                "RABBITMQ_PASSWORD": "test-password",
                "RABBITMQ_PATH": "/",
                "RABBITMQ_PORT": "5672",
                "RABBITMQ_QUERY": "",
                "RABBITMQ_SCHEME": "amqp",
                "RABBITMQ_USERNAME": "flask-k8s",
            },
            id="Empty vhost",
        ),
    ],
)
def test_rabbitmq_relation_gen_environment(relation_data, expected_env):
    """
    arrange: A RabbitMQRelation whose requirer returns the given broker information.
    act: Call gen_environment.
    assert: The expected environment variables are generated.
    """
    relation = _make_relation(MagicMock(), RabbitMQRelation, "rabbitmq")
    relation._requirer = MagicMock()
    relation._requirer.get_relation_data.return_value = relation_data
    assert relation.gen_environment() == expected_env


@pytest.mark.parametrize("optional", [True, False])
def test_database_relation_ensure_ready_with_data(optional):
    """
    arrange: A DatabaseRelation containing database data.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_database_relation(MagicMock(), DatabaseRelation, "postgresql", optional)
    assert relation.ensure_ready() is None
    relation._requirer.to_relation_data.assert_called_once_with()


@pytest.mark.parametrize("optional", [True, False])
def test_database_relation_not_ready_without_data(optional):
    """
    arrange: A configured DatabaseRelation with no database data.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the database endpoint.
    """
    relation = _make_database_relation(MagicMock(), DatabaseRelation, "postgresql", optional)
    relation._requirer.to_relation_data.return_value = None
    with pytest.raises(RelationDataError, match="postgresql relation data is not ready") as exc:
        relation.ensure_ready()
    assert exc.value.relation == "postgresql"


def test_database_relation_ensure_ready_wraps_invalid_data():
    """
    arrange: A DatabaseRelation whose requirer raises on invalid relation data.
    act: Call ensure_ready.
    assert: The error is re-raised as RelationDataError for the endpoint.
    """
    relation = _make_database_relation(MagicMock(), DatabaseRelation, "mysql")
    error = InvalidRelationDataError("Invalid database relation data", "mysql")
    relation._requirer.to_relation_data.side_effect = error
    with pytest.raises(RelationDataError) as exc:
        relation.ensure_ready()
    assert exc.value.relation == "mysql"
    assert exc.value.__cause__ is error


def test_database_relation_ensure_ready_when_not_configured():
    """
    arrange: A DatabaseRelation without a configured requirer.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_database_relation(MagicMock(), DatabaseRelation, "postgresql")
    relation._requirer = None
    assert relation.ensure_ready() is None


@pytest.mark.parametrize(
    "interface_name, database_name",
    [
        pytest.param("postgresql_client", "postgresql", id="postgresql"),
        pytest.param("mysql_client", "mysql", id="mysql"),
        pytest.param("mongodb_client", "mongodb", id="mongodb"),
    ],
)
def test_database_relation_classes_use_interface_name(interface_name, database_name):
    """
    arrange: A charm metadata declaring a database endpoint with the given interface.
    act: Build the built-in database relation classes.
    assert: The endpoint class carries the endpoint, interface and database name.
    """
    ((relation_class),) = database_relation_classes({"main-db": interface_name})
    assert relation_class.relation_name == "main-db"
    assert relation_class.interface_name == interface_name
    assert relation_class.database_name == database_name


def test_database_relation_classes_skip_other_interfaces():
    """
    arrange: A charm metadata declaring endpoints that are not database endpoints,
        including one named after a database but with another interface.
    act: Build the built-in database relation classes.
    assert: No database relation class is built for those endpoints.
    """
    assert (
        database_relation_classes(
            {"s3": "s3", "main-db": None, "postgresql": "mysql_client_other"}
        )
        == []
    )


def test_database_relation_classes_take_database_name_from_interface():
    """
    arrange: A charm metadata declaring an endpoint named after a different database.
    act: Build the built-in database relation classes.
    assert: The database name follows the interface, not the endpoint name.
    """
    ((relation_class),) = database_relation_classes({"postgresql": "mysql_client"})
    assert relation_class.relation_name == "postgresql"
    assert relation_class.database_name == "mysql"


@pytest.mark.parametrize(
    "relation_data, database_name, expected_env",
    [
        pytest.param(None, "postgresql", {}, id="No relation data"),
        pytest.param(
            PaaSDatabaseRelationData(uris="postgresql://user:pwd@test-postgresql:5432/test-db"),
            "postgresql",
            {
                "POSTGRESQL_DB_CONNECT_STRING": "postgresql://user:pwd@test-postgresql:5432/test-db",
                "POSTGRESQL_DB_FRAGMENT": "",
                "POSTGRESQL_DB_HOSTNAME": "test-postgresql",
                "POSTGRESQL_DB_NAME": "test-db",
                "POSTGRESQL_DB_NETLOC": "user:pwd@test-postgresql:5432",
                "POSTGRESQL_DB_PARAMS": "",
                "POSTGRESQL_DB_PASSWORD": "pwd",
                "POSTGRESQL_DB_PATH": "/test-db",
                "POSTGRESQL_DB_PORT": "5432",
                "POSTGRESQL_DB_QUERY": "",
                "POSTGRESQL_DB_SCHEME": "postgresql",
                "POSTGRESQL_DB_USERNAME": "user",
            },
            id="PostgreSQL data",
        ),
        pytest.param(
            PaaSDatabaseRelationData(uris="mysql://user:pwd@test-mysql:3306/test-db"),
            "mysql",
            {
                "MYSQL_DB_CONNECT_STRING": "mysql://user:pwd@test-mysql:3306/test-db",
                "MYSQL_DB_FRAGMENT": "",
                "MYSQL_DB_HOSTNAME": "test-mysql",
                "MYSQL_DB_NAME": "test-db",
                "MYSQL_DB_NETLOC": "user:pwd@test-mysql:3306",
                "MYSQL_DB_PARAMS": "",
                "MYSQL_DB_PASSWORD": "pwd",
                "MYSQL_DB_PATH": "/test-db",
                "MYSQL_DB_PORT": "3306",
                "MYSQL_DB_QUERY": "",
                "MYSQL_DB_SCHEME": "mysql",
                "MYSQL_DB_USERNAME": "user",
            },
            id="MySQL data",
        ),
    ],
)
def test_database_relation_gen_environment(relation_data, database_name, expected_env):
    """
    arrange: A DatabaseRelation whose requirer returns the given database data.
    act: Call gen_environment.
    assert: The expected environment variables are generated.
    """
    relation = _make_database_relation(MagicMock(), DatabaseRelation, "main-db")
    relation.database_name = database_name
    relation._requirer.to_relation_data.return_value = relation_data
    assert relation.gen_environment() == expected_env


@pytest.mark.parametrize(
    "relation_data, expected_fields",
    [
        pytest.param(None, {}, id="No relation data"),
        pytest.param(
            PaaSRabbitMQRelationData(
                vhost="/",
                port=5672,
                hostname="rabbitmq.example.com",
                username="flask-k8s",
                password="test-password",
            ),
            {
                "vhost": "/",
                "port": "5672",
                "hostname": "rabbitmq.example.com",
                "username": "flask-k8s",
                "password": "test-password",
                "hostnames": "[]",
                "connect_string": "amqp://flask-k8s:test-password@rabbitmq.example.com:5672/%2F",
                "scheme": "amqp",
                "netloc": "flask-k8s:test-password@rabbitmq.example.com:5672",
                "path": "/%2F",
                "params": "",
                "query": "",
                "fragment": "",
            },
            id="Broker data",
        ),
    ],
)
def test_rabbitmq_relation_template_fields(relation_data, expected_fields):
    """
    arrange: A RabbitMQRelation whose requirer returns the given broker information.
    act: Call template_fields.
    assert: The relation data and connection URL fields are exposed to env templates.
    """
    relation = _make_relation(MagicMock(), RabbitMQRelation, "rabbitmq")
    relation._requirer = MagicMock()
    relation._requirer.get_relation_data.return_value = relation_data
    assert relation.template_fields() == expected_fields


@pytest.mark.parametrize("optional", [True, False])
def test_http_proxy_relation_ensure_ready_with_data(optional):
    """
    arrange: An HttpProxyRelation with a ready proxy response.
    act: Call ensure_ready.
    assert: Returns None without raising an exception.
    """
    relation = _make_relation(MagicMock(), HttpProxyRelation, "http-proxy", optional=optional)
    relation._requirer = MagicMock()
    assert relation.ensure_ready() is None
    relation._requirer.fetch_proxies.assert_called_once_with()


def test_http_proxy_relation_ensure_ready_wraps_unavailable_data():
    """
    arrange: A configured HttpProxyRelation whose requirer reports unavailable proxies.
    act: Call ensure_ready.
    assert: Raises RelationDataError identifying the http-proxy endpoint.
    """
    relation = _make_relation(MagicMock(), HttpProxyRelation, "http-proxy")
    relation._requirer = MagicMock()
    error = HttpProxyRelationDataError("HTTP proxy relation data is unavailable")
    relation._requirer.fetch_proxies.side_effect = error
    with pytest.raises(RelationDataError, match="HTTP proxy relation data is unavailable") as exc:
        relation.ensure_ready()
    assert type(exc.value) is RelationDataError
    assert exc.value.relation == "http-proxy"
    assert exc.value.__cause__ is error


def test_http_proxy_relation_ensure_ready_when_not_configured():
    """
    arrange: An HttpProxyRelation without a configured requirer.
    act: Call ensure_ready and the environment and template helpers.
    assert: Returns None and empty mappings without raising an exception.
    """
    relation = _make_relation(MagicMock(), HttpProxyRelation, "http-proxy")
    assert relation.ensure_ready() is None
    assert relation.get_relation_data() is None
    assert relation.gen_environment() == {}
    assert relation.template_fields() == {}


def test_http_proxy_relation_without_relation():
    """
    arrange: An HttpProxyRelation whose endpoint has no relation.
    act: Call the relation data, environment and template helpers.
    assert: No proxy data is read and empty mappings are returned.
    """
    charm_mock = MagicMock()
    charm_mock.model.get_relation.return_value = None
    relation = _make_relation(charm_mock, HttpProxyRelation, "http-proxy")
    relation._requirer = MagicMock()
    assert relation.get_relation_data() is None
    assert relation.gen_environment() == {}
    assert relation.template_fields() == {}
    relation._requirer.fetch_proxies.assert_not_called()


def test_http_proxy_relation_with_broken_relation():
    """
    arrange: An HttpProxyRelation whose relation is no longer active.
    act: Call get_relation_data.
    assert: The provider data is ignored so the environment drops the proxy variables.
    """
    charm_mock = MagicMock()
    charm_mock.model.get_relation.return_value = MagicMock(active=False)
    relation = _make_relation(charm_mock, HttpProxyRelation, "http-proxy")
    relation._requirer = MagicMock()
    assert relation.get_relation_data() is None
    relation._requirer.fetch_proxies.assert_not_called()


def test_http_proxy_relation_with_unavailable_data():
    """
    arrange: An HttpProxyRelation whose requirer reports unavailable proxies.
    act: Call the relation data and environment helpers.
    assert: No proxy data is returned and no exception is raised.
    """
    relation = _make_relation(MagicMock(), HttpProxyRelation, "http-proxy")
    relation._requirer = MagicMock()
    relation._requirer.fetch_proxies.side_effect = HttpProxyRelationDataError("unavailable")
    assert relation.get_relation_data() is None
    assert relation.gen_environment() == {}
    assert relation.template_fields() == {}


@pytest.mark.parametrize(
    "relation_data, expected_env",
    [
        pytest.param(None, {}, id="No relation data"),
        pytest.param(
            ProxyConfig(http_proxy="", https_proxy=""),
            {},
            id="Empty proxy data",
        ),
        pytest.param(
            ProxyConfig(
                http_proxy="http://proxy.test:3128", https_proxy="https://proxy.test:3128"
            ),
            {
                "http_proxy": "http://proxy.test:3128",
                "HTTP_PROXY": "http://proxy.test:3128",
                "https_proxy": "https://proxy.test:3128",
                "HTTPS_PROXY": "https://proxy.test:3128",
            },
            id="Proxy data",
        ),
    ],
)
def test_http_proxy_relation_gen_environment(relation_data, expected_env):
    """
    arrange: An HttpProxyRelation whose requirer returns the given proxy configuration.
    act: Call gen_environment.
    assert: The proxy URLs are exported in lower and upper case.
    """
    relation = _make_relation(MagicMock(), HttpProxyRelation, "http-proxy")
    relation._requirer = MagicMock()
    relation._requirer.fetch_proxies.return_value = relation_data
    assert relation.gen_environment() == expected_env


@pytest.mark.parametrize(
    "relation_data, expected_fields",
    [
        pytest.param(None, {}, id="No relation data"),
        pytest.param(
            ProxyConfig(
                http_proxy="http://proxy.test:3128", https_proxy="https://proxy.test:3128"
            ),
            {"http_proxy": "http://proxy.test:3128", "https_proxy": "https://proxy.test:3128"},
            id="Proxy data",
        ),
    ],
)
def test_http_proxy_relation_template_fields(relation_data, expected_fields):
    """
    arrange: An HttpProxyRelation whose requirer returns the given proxy configuration.
    act: Call template_fields.
    assert: The proxy URLs are exposed to env templates.
    """
    relation = _make_relation(MagicMock(), HttpProxyRelation, "http-proxy")
    relation._requirer = MagicMock()
    relation._requirer.fetch_proxies.return_value = relation_data
    assert relation.template_fields() == expected_fields


@pytest.mark.parametrize(
    "relation_data, expected_fields",
    [
        pytest.param(None, {}, id="No relation data"),
        pytest.param(
            PaaSDatabaseRelationData(uris="postgresql://user:pwd@test-postgresql:5432/test-db"),
            {
                "uris": "postgresql://user:pwd@test-postgresql:5432/test-db",
                "connect_string": "postgresql://user:pwd@test-postgresql:5432/test-db",
                "scheme": "postgresql",
                "netloc": "user:pwd@test-postgresql:5432",
                "path": "/test-db",
                "params": "",
                "query": "",
                "fragment": "",
                "hostname": "test-postgresql",
                "port": "5432",
                "username": "user",
                "password": "pwd",
                "name": "test-db",
            },
            id="PostgreSQL data",
        ),
    ],
)
def test_database_relation_template_fields(relation_data, expected_fields):
    """
    arrange: A DatabaseRelation whose requirer returns the given database data.
    act: Call template_fields.
    assert: The relation data and the connection URL parts are exposed.
    """
    relation = _make_database_relation(MagicMock(), DatabaseRelation, "postgresql")
    relation._requirer.to_relation_data.return_value = relation_data
    assert relation.template_fields() == expected_fields


def test_database_relation_setup_creates_requirer_for_endpoint():
    """
    arrange: A DatabaseRelation built for a declared endpoint.
    act: Call setup.
    assert: The requirer is created with the endpoint and the app database name.
    """
    charm_mock = MagicMock()
    relation = DatabaseRelation.__new__(DatabaseRelation)
    relation.relation_name = "main-db"
    relation.database_name = "postgresql"
    relation._charm = charm_mock
    relation._context = MagicMock(app_name="test-app")
    relation._required = False
    relation._requirer = None
    with patch("paas_charm.databases.PaaSDatabaseRequires") as requirer_class:
        relation.setup(MagicMock())
    requirer_class.assert_called_once_with(
        charm_mock, relation_name="main-db", database_name="test-app"
    )


def test_database_relation_get_relation_data_when_not_configured():
    """
    arrange: A DatabaseRelation without a configured requirer.
    act: Call get_relation_data.
    assert: Returns None without raising an exception.
    """
    relation = _make_database_relation(MagicMock(), DatabaseRelation, "postgresql")
    relation._requirer = None
    assert relation.get_relation_data() is None
    assert relation.gen_environment() == {}


def test_database_relation_setup_observes_lifecycle_events():
    """
    arrange: A DatabaseRelation whose endpoint declares a database interface.
    act: Call setup.
    assert: database_created and endpoints_changed re-run migrations, relation_broken
        reconciles without re-running them, and the raw relation_changed event is not
        observed a second time.
    """
    charm_mock = MagicMock()
    charm_mock.framework.meta.requires = {
        "postgresql": SimpleNamespace(interface_name="postgresql_client", optional=True)
    }
    relation = DatabaseRelation.__new__(DatabaseRelation)
    relation.relation_name = "postgresql"
    relation.interface_name = ""
    relation.database_name = ""
    relation._charm = charm_mock
    relation._context = MagicMock(app_name="test-app")
    relation._requirer = None
    on_change = MagicMock()
    with patch("paas_charm.databases.PaaSDatabaseRequires") as requirer_class:
        relation.setup(on_change)
    requirer_class.assert_called_once_with(
        charm_mock, relation_name="postgresql", database_name="test-app"
    )
    observed = {call.args[0]: call.args[1] for call in charm_mock.framework.observe.call_args_list}
    requirer = requirer_class.return_value
    broken = charm_mock.on.__getitem__.return_value.relation_broken
    changed = charm_mock.on.__getitem__.return_value.relation_changed

    # `rerun_migrations` is captured in the observer closure, so assert on the callback.
    observed[requirer.on.database_created](MagicMock())
    on_change.assert_called_once_with(rerun_migrations=True)
    on_change.reset_mock()
    observed[requirer.on.endpoints_changed](MagicMock())
    on_change.assert_called_once_with(rerun_migrations=True)
    on_change.reset_mock()
    observed[broken](MagicMock())
    on_change.assert_called_once_with(rerun_migrations=False)

    # `DatabaseRequires` emits the events above from the raw relation_changed hook, so
    # observing it too would reconcile twice per provider update.
    assert changed not in observed


@pytest.mark.parametrize(
    "relation_name, database_type, endpoint_data, expected_uri",
    [
        pytest.param(
            "postgresql",
            "postgresql",
            {"endpoints": "test-postgresql:5432", "username": "u", "password": "p"},
            "postgresql://u:p@test-postgresql:5432/test-app",
            id="endpoint named after the database type",
        ),
        pytest.param(
            "main-db",
            "postgresql",
            {"endpoints": "test-postgresql:5432", "username": "u", "password": "p"},
            "postgresql://u:p@test-postgresql:5432/test-app",
            id="endpoint named differently from the database type",
        ),
        pytest.param(
            "main-db",
            "mongodb",
            {
                "database": "test-db",
                "endpoints": "test-mongo:27017,test-mongo-2:27017",
                "username": "u",
                "password": "p",
            },
            "mongodb://u:p@test-mongo:27017/test-db",
            id="database name from the provider",
        ),
    ],
)
def test_paas_database_requires_uses_database_type_as_scheme(
    relation_name, database_type, endpoint_data, expected_uri, monkeypatch
):
    """
    arrange: A database requirer for an endpoint whose name may differ from the database type.
    act: to_relation_data is called for a provider publishing connection fields.
    assert: The URI scheme is the database type, not the endpoint name.
    """
    requirer = PaaSDatabaseRequires.__new__(PaaSDatabaseRequires)
    requirer.relation_name = relation_name
    requirer.database = "test-app"
    requirer.database_type = database_type
    monkeypatch.setattr(
        requirer, "fetch_relation_data", MagicMock(return_value={"0": endpoint_data})
    )
    assert requirer.to_relation_data() == PaaSDatabaseRelationData(uris=expected_uri)


def test_database_relation_setup_passes_database_type_to_requirer():
    """
    arrange: A DatabaseRelation for a ``main-db`` endpoint with the postgresql interface.
    act: Call setup.
    assert: The requirer knows the database type separately from the endpoint name.
    """
    charm_mock = MagicMock()
    relation = DatabaseRelation.__new__(DatabaseRelation)
    relation.relation_name = "main-db"
    relation.database_name = "postgresql"
    relation._charm = charm_mock
    relation._context = MagicMock(app_name="test-app")
    relation._requirer = None
    with patch("paas_charm.databases.PaaSDatabaseRequires") as requirer_class:
        relation.setup(MagicMock())
    requirer_class.assert_called_once_with(
        charm_mock, relation_name="main-db", database_name="test-app"
    )
    assert requirer_class.return_value.database_type == "postgresql"
