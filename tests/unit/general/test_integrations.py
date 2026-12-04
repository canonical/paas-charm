# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Integrations unit tests."""

import dataclasses
import json
import pathlib
import unittest
import uuid
from types import NoneType
from unittest.mock import MagicMock, patch

import pytest
from charmlibs.interfaces.openfga import OpenfgaProviderAppData, OpenFGARequires
from charmlibs.interfaces.smtp import (
    AuthType,
    SmtpRelationData,
    TransportSecurity,
)
from charms.saml_integrator.v0.saml import SamlEndpoint
from dpcharmlibs.interfaces import ValkeyResponseModel
from ops import ActiveStatus, BlockedStatus, RelationMeta, RelationRole, testing

import paas_charm
from examples.django.charm.src.charm import DjangoCharm
from examples.expressjs.charm.src.charm import ExpressJSCharm
from examples.fastapi.charm.src.charm import FastAPICharm
from examples.flask.charm.src.charm import FlaskCharm
from examples.go.charm.src.charm import GoCharm
from paas_charm._gunicorn.webserver import GunicornWebserver, WebserverConfig
from paas_charm._gunicorn.workload_config import create_workload_config
from paas_charm._gunicorn.wsgi_app import WsgiApp
from paas_charm.app import App
from paas_charm.charm_state import CharmState, IntegrationsState
from paas_charm.databases import PaaSDatabaseRelationData
from paas_charm.exceptions import CharmConfigInvalidError, RelationDataError
from paas_charm.http_proxy import PaaSHttpProxyRequirer
from paas_charm.opensearch import OpenSearchRelation, PaaSOpenSearchRelationData
from paas_charm.rabbitmq import PaaSRabbitMQRelationData
from paas_charm.s3 import PaaSS3RelationData, S3Relation
from paas_charm.saml import PaaSSAMLRelationData, SamlRelation
from paas_charm.smtp import SmtpRelation
from paas_charm.valkey import ValkeyRelation
from tests.unit.flask.constants import (
    INTEGRATIONS_RELATION_DATA,
    OPENFGA_RELATION_DATA_EXAMPLE,
    SMTP_RELATION_DATA_EXAMPLE,
)

S3_CA_CHAIN = [
    "-----BEGIN CERTIFICATE-----\nTHE FIRST LONG CERTIFICATE\n-----END CERTIFICATE-----",
    "-----BEGIN CERTIFICATE-----\nTHE SECOND LONG CERTIFICATE\n-----END CERTIFICATE-----",
]
S3_ATTRIBUTES = [
    "header1:value1",
    "header2:value2",
]
OPENSEARCH_ENDPOINTS = "10.1.1.1:9200,10.1.1.2:9200"
OPENSEARCH_USERNAME = "opensearch-client_7"
OPENSEARCH_PASSWORD = "test-opensearch-password"
OPENSEARCH_TLS_CA = (
    "-----BEGIN CERTIFICATE-----\nTHE INTERMEDIATE CA CERTIFICATE\n-----END CERTIFICATE-----\n"
    "-----BEGIN CERTIFICATE-----\nTHE ROOT CA CERTIFICATE\n-----END CERTIFICATE-----"
)
OPENSEARCH_INDEX = "test-index"
OPENSEARCH_TLS_CA_FILE = "/tmp/paas-charm/opensearch-ca.pem"
OPENSEARCH_VARIABLES = {
    "OPENSEARCH_ENDPOINTS": OPENSEARCH_ENDPOINTS,
    "OPENSEARCH_USERNAME": OPENSEARCH_USERNAME,
    "OPENSEARCH_PASSWORD": OPENSEARCH_PASSWORD,
    "OPENSEARCH_TLS_CA": OPENSEARCH_TLS_CA,
    "OPENSEARCH_TLS_CA_FILE": OPENSEARCH_TLS_CA_FILE,
}


def _opensearch_relation_data(state_dict: dict, **optional: str) -> dict[str, str]:
    """Build the data that the OpenSearch provider shares.

    Args:
        state_dict: The framework state to add the provider's secrets to.
        **optional: The optional provider fields, such as the index and the version.

    Returns:
        The provider relation data, with the secret fields pointing to the state secrets.
    """
    user_secret = testing.Secret(
        tracked_content={"username": OPENSEARCH_USERNAME, "password": OPENSEARCH_PASSWORD}
    )
    tls_secret = testing.Secret(tracked_content={"tls": "True", "tls-ca": OPENSEARCH_TLS_CA})
    state_dict["secrets"].extend([user_secret, tls_secret])
    return {
        "endpoints": OPENSEARCH_ENDPOINTS,
        "secret-user": user_secret.id,
        "secret-tls": tls_secret.id,
        **optional,
    }


def _opensearch_variables(out: testing.State, framework: str) -> dict[str, str]:
    """Return the OpenSearch variables of the framework workload.

    Args:
        out: The state after the event.
        framework: The service name of the framework workload.

    Returns:
        The environment entries of the service that the relation sets.
    """
    environment = out.get_container("app").plan.services[framework].environment
    return {key: value for key, value in environment.items() if key.startswith("OPENSEARCH_")}


def _generate_map_integrations_to_env_parameters(prefix: str = ""):
    empty_env = pytest.param(
        IntegrationsState(),
        prefix,
        {},
        id="no new env vars",
    )
    return [empty_env]


def _test_integrations_state_build_parameters():
    relation_dict: dict[str, str] = {
        "valkey": None,
        "database": {},
        "s3": None,
        "saml_relation_data": None,
        "rabbitmq": None,
        "tempo_relation_data": None,
        "smtp_relation_data": None,
        "openfga_relation_data": None,
    }

    return [
        pytest.param(
            {**relation_dict, "s3": INTEGRATIONS_RELATION_DATA["s3"]["app_data"]},
            False,
            id="S3 correct parameters",
        ),
        pytest.param(
            {**relation_dict, "smtp_relation_data": SMTP_RELATION_DATA_EXAMPLE},
            False,
            id="Smtp correct parameters",
        ),
        pytest.param(
            {**relation_dict, "smtp_relation_data": {}},
            False,
            id="Smtp empty parameters",
        ),
        pytest.param(
            {
                **relation_dict,
                "rabbitmq_uri": "amqp://test-app:3m036hhyiDHs@rabbitmq-k8s-endpoints.testing.svc.cluster.local:5672/",
            },
            False,
            id="RabbitMQ correct parameters",
        ),
        pytest.param(
            {**relation_dict, "rabbitmq_uri": "http://valkeyuri"},
            False,
            id="RabbitMQ empty parameters",
        ),
        pytest.param(
            {**relation_dict, "openfga_relation_data": OPENFGA_RELATION_DATA_EXAMPLE},
            False,
            id="OpenFGA correct parameters",
        ),
        pytest.param(
            {**relation_dict, "openfga_relation_data": {}},
            False,
            id="OpenFGA empty parameters",
        ),
    ]


def _test_integrations_env_parameters():

    parameters_with_empty_prefix = _generate_map_integrations_to_env_parameters()

    return [pytest.param(p.values[0], p.values[2], id=p.id) for p in parameters_with_empty_prefix]


@pytest.mark.parametrize(
    "integrations, expected_env",
    [
        pytest.param(
            IntegrationsState(
                databases_relation_data={
                    "postgresql": PaaSDatabaseRelationData(
                        uris="postgresql://testingusername:testingpassword@netlocation.test:5432/"
                        "testingdbname?parameter=testparam"
                    )
                }
            ),
            {
                "POSTGRESQL_DB_CONNECT_STRING": "postgresql://testingusername:testingpassword@netlocation.test:5432/testingdbname?parameter=testparam",
                "POSTGRESQL_DB_FRAGMENT": "",
                "POSTGRESQL_DB_HOSTNAME": "netlocation.test",
                "POSTGRESQL_DB_NAME": "testingdbname",
                "POSTGRESQL_DB_NETLOC": "testingusername:testingpassword@netlocation.test:5432",
                "POSTGRESQL_DB_PARAMS": "",
                "POSTGRESQL_DB_PASSWORD": "testingpassword",
                "POSTGRESQL_DB_PATH": "/testingdbname",
                "POSTGRESQL_DB_PORT": "5432",
                "POSTGRESQL_DB_QUERY": "parameter=testparam",
                "POSTGRESQL_DB_SCHEME": "postgresql",
                "POSTGRESQL_DB_USERNAME": "testingusername",
            },
            id="Postgres (Full DSN)",
        ),
        pytest.param(
            IntegrationsState(
                databases_relation_data={
                    "postgresql": PaaSDatabaseRelationData(uris="postgresql://netlocation.test")
                }
            ),
            {
                "POSTGRESQL_DB_CONNECT_STRING": "postgresql://netlocation.test",
                "POSTGRESQL_DB_FRAGMENT": "",
                "POSTGRESQL_DB_HOSTNAME": "netlocation.test",
                "POSTGRESQL_DB_NETLOC": "netlocation.test",
                "POSTGRESQL_DB_PARAMS": "",
                "POSTGRESQL_DB_PATH": "",
                "POSTGRESQL_DB_QUERY": "",
                "POSTGRESQL_DB_SCHEME": "postgresql",
            },
            id="Postgres (Minimum DSN)",
        ),
        pytest.param(
            IntegrationsState(
                databases_relation_data={
                    "msyql": PaaSDatabaseRelationData(
                        uris="mysql://testingusername:testingpassword@localhost:3306/testingdbname"
                    )
                }
            ),
            {
                "MSYQL_DB_CONNECT_STRING": "mysql://testingusername:testingpassword@localhost:3306/testingdbname",
                "MSYQL_DB_FRAGMENT": "",
                "MSYQL_DB_HOSTNAME": "localhost",
                "MSYQL_DB_NAME": "testingdbname",
                "MSYQL_DB_NETLOC": "testingusername:testingpassword@localhost:3306",
                "MSYQL_DB_PARAMS": "",
                "MSYQL_DB_PASSWORD": "testingpassword",
                "MSYQL_DB_PATH": "/testingdbname",
                "MSYQL_DB_PORT": "3306",
                "MSYQL_DB_QUERY": "",
                "MSYQL_DB_SCHEME": "mysql",
                "MSYQL_DB_USERNAME": "testingusername",
            },
            id="MySQL",
        ),
        pytest.param(
            IntegrationsState(
                databases_relation_data={
                    "mongodb": PaaSDatabaseRelationData(
                        uris="mongodb+srv://testinguser:testingpassword@cluster0.example.mongodb.net/?retryWrites=true&w=majority"
                    )
                }
            ),
            {
                "MONGODB_DB_CONNECT_STRING": "mongodb+srv://testinguser:testingpassword@cluster0.example.mongodb.net/?retryWrites=true&w=majority",
                "MONGODB_DB_FRAGMENT": "",
                "MONGODB_DB_HOSTNAME": "cluster0.example.mongodb.net",
                "MONGODB_DB_NAME": "",
                "MONGODB_DB_NETLOC": "testinguser:testingpassword@cluster0.example.mongodb.net",
                "MONGODB_DB_PARAMS": "",
                "MONGODB_DB_PASSWORD": "testingpassword",
                "MONGODB_DB_PATH": "/",
                "MONGODB_DB_QUERY": "retryWrites=true&w=majority",
                "MONGODB_DB_SCHEME": "mongodb+srv",
                "MONGODB_DB_USERNAME": "testinguser",
            },
            id="MongoDB",
        ),
        pytest.param(
            IntegrationsState(
                openfga=OpenfgaProviderAppData(
                    store_id="test-store-id",
                    token="test-token",
                    grpc_api_url="localhost:8081",
                    http_api_url="localhost:8080",
                )
            ),
            {
                "FGA_GRPC_API_URL": "localhost:8081",
                "FGA_HTTP_API_URL": "localhost:8080",
                "FGA_STORE_ID": "test-store-id",
                "FGA_TOKEN": "test-token",
            },
            id="OpenFGA",
        ),
        pytest.param(
            IntegrationsState(
                rabbitmq=PaaSRabbitMQRelationData(
                    vhost="/",
                    port=5672,
                    hostname="testinghostname",
                    username="testingusername",
                    password="testingpassword",
                )
            ),
            {
                "RABBITMQ_CONNECT_STRING": "amqp://testingusername:testingpassword@testinghostname:5672/%2F",
                "RABBITMQ_FRAGMENT": "",
                "RABBITMQ_HOSTNAME": "testinghostname",
                "RABBITMQ_NETLOC": "testingusername:testingpassword@testinghostname:5672",
                "RABBITMQ_PARAMS": "",
                "RABBITMQ_PASSWORD": "testingpassword",
                "RABBITMQ_PATH": "/%2F",
                "RABBITMQ_PORT": "5672",
                "RABBITMQ_QUERY": "",
                "RABBITMQ_SCHEME": "amqp",
                "RABBITMQ_USERNAME": "testingusername",
                "RABBITMQ_VHOST": "/",
            },
            id="RabbitMQ",
        ),
    ],
)
def test_generate_integration_environments(
    integrations: IntegrationsState, expected_env: dict[str, str]
):
    """
    arrange: given integration state.
    act: when _generate_integration_environments is called.
    assert: expected environment variables are populated.
    """
    charm_state = MagicMock()
    charm_state.integrations = integrations
    app = App(
        container=MagicMock(),
        charm_state=charm_state,
        workload_config=MagicMock(),
        database_migration=MagicMock(),
    )
    assert app._generate_integration_environments() == expected_env


@pytest.mark.parametrize(
    "relation_env, expected_env",
    [
        pytest.param(
            ValkeyRelation._generate_valkey_env(
                ValkeyResponseModel(
                    endpoints="valkey://localhost:6379?db=0&timeout=5",
                    username="testingusername",
                    password="testingpassword",
                )
            ),
            {
                "VALKEY_DB_CONNECT_STRING": "valkey://testingusername:testingpassword@localhost:6379?db=0&timeout=5",
                "VALKEY_DB_FRAGMENT": "",
                "VALKEY_DB_HOSTNAME": "localhost",
                "VALKEY_DB_NETLOC": "testingusername:testingpassword@localhost:6379",
                "VALKEY_DB_PARAMS": "",
                "VALKEY_DB_PASSWORD": "testingpassword",
                "VALKEY_DB_PATH": "",
                "VALKEY_DB_PORT": "6379",
                "VALKEY_DB_QUERY": "db=0&timeout=5",
                "VALKEY_DB_READ_ONLY_ENDPOINTS": "",
                "VALKEY_DB_SCHEME": "valkey",
                "VALKEY_DB_SENTINEL_ENDPOINTS": "",
                "VALKEY_DB_USERNAME": "testingusername",
                "VALKEY_MODE": "",
                "VALKEY_VERSION": "",
            },
            id="Valkey",
        ),
        pytest.param(
            S3Relation._generate_s3_env(
                PaaSS3RelationData.model_construct(
                    access_key="TESTINGACCESSKEY",
                    secret_key="TESTINGSECRETKEY",
                    region="us-west-1",
                    storage_class="STANDARD",
                    bucket="my-example-bucket",
                    endpoint="https://s3.storagebucket.internal",
                    path="uploads/",
                    s3_api_version="2006-03-01",
                    s3_uri_style="path",
                    tls_ca_chain=S3_CA_CHAIN,
                    attributes=S3_ATTRIBUTES,
                )
            ),
            {
                "S3_ACCESS_KEY": "TESTINGACCESSKEY",
                "S3_ADDRESSING_STYLE": "path",
                "S3_API_VERSION": "2006-03-01",
                "S3_BUCKET": "my-example-bucket",
                "S3_ENDPOINT": "https://s3.storagebucket.internal",
                "S3_PATH": "uploads/",
                "S3_REGION": "us-west-1",
                "S3_SECRET_KEY": "TESTINGSECRETKEY",
                "S3_STORAGE_CLASS": "STANDARD",
                "S3_URI_STYLE": "path",
                "S3_ATTRIBUTES": json.dumps(S3_ATTRIBUTES),
                "S3_TLS_CA_CHAIN": json.dumps(S3_CA_CHAIN),
            },
            id="S3",
        ),
        pytest.param(
            S3Relation._generate_s3_env(
                PaaSS3RelationData.model_construct(
                    access_key="TESTINGACCESSKEY",
                    secret_key="TESTINGSECRETKEY",
                    bucket="my-example-bucket",
                    tls_ca_chain=S3_CA_CHAIN,
                )
            ),
            {
                "S3_ACCESS_KEY": "TESTINGACCESSKEY",
                "S3_BUCKET": "my-example-bucket",
                "S3_SECRET_KEY": "TESTINGSECRETKEY",
                "S3_TLS_CA_CHAIN": json.dumps(S3_CA_CHAIN),
            },
            id="S3 TLS CA chain without attributes",
        ),
        pytest.param(
            SamlRelation._generate_saml_env(
                PaaSSAMLRelationData(
                    entity_id="testing-entity-id",
                    metadata_url="https://saml.example.com/metadata.xml",
                    certificates=("TESTINGCERTIFICATE",),
                    endpoints=(
                        SamlEndpoint(
                            name="SingleSignOnService",
                            url="http://test-single-signon-url.test",
                            binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
                            response_url="http://test-response-url.test",
                        ),
                    ),
                )
            ),
            {
                "SAML_ENTITY_ID": "testing-entity-id",
                "SAML_METADATA_URL": "https://saml.example.com/metadata.xml",
                "SAML_SIGNING_CERTIFICATE": "TESTINGCERTIFICATE",
                "SAML_SINGLE_SIGN_ON_REDIRECT_URL": "http://test-single-signon-url.test/",
            },
            id="SAML",
        ),
        pytest.param(
            SmtpRelation._generate_smtp_env(
                SmtpRelationData(
                    host="smtp.example.com",
                    port=587,
                    user="testingusername",
                    password="testingpassword",
                    password_id=None,
                    auth_type=AuthType.PLAIN,
                    transport_security=TransportSecurity.STARTTLS,
                    domain="example.com",
                    skip_ssl_verify=False,
                )
            ),
            {
                "SMTP_AUTH_TYPE": "plain",
                "SMTP_DOMAIN": "example.com",
                "SMTP_HOST": "smtp.example.com",
                "SMTP_PASSWORD": "testingpassword",
                "SMTP_PORT": "587",
                "SMTP_SKIP_SSL_VERIFY": "False",
                "SMTP_TRANSPORT_SECURITY": "starttls",
                "SMTP_USER": "testingusername",
            },
            id="SMTP",
        ),
        pytest.param(
            OpenSearchRelation._generate_opensearch_env(
                PaaSOpenSearchRelationData.model_validate(
                    {
                        "endpoints": OPENSEARCH_ENDPOINTS,
                        "username": OPENSEARCH_USERNAME,
                        "password": OPENSEARCH_PASSWORD,
                        "tls-ca": OPENSEARCH_TLS_CA,
                        "index": OPENSEARCH_INDEX,
                        "version": "2.19.0",
                    }
                )
            ),
            {
                **OPENSEARCH_VARIABLES,
                "OPENSEARCH_INDEX": OPENSEARCH_INDEX,
                "OPENSEARCH_VERSION": "2.19.0",
            },
            id="OpenSearch",
        ),
        pytest.param(
            OpenSearchRelation._generate_opensearch_env(
                PaaSOpenSearchRelationData.model_validate(
                    {
                        "endpoints": OPENSEARCH_ENDPOINTS,
                        "username": OPENSEARCH_USERNAME,
                        "password": OPENSEARCH_PASSWORD,
                        "tls-ca": OPENSEARCH_TLS_CA,
                    }
                )
            ),
            OPENSEARCH_VARIABLES,
            id="OpenSearch without index and version",
        ),
    ],
)
def test_custom_relation_environments(relation_env, expected_env):
    """
    arrange: a custom relation whose gen_environment returns the generated env.
    act: generate the integration environments of the app.
    assert: the relation environment variables are in the app environment.
    """
    relation = MagicMock()
    relation.gen_environment.return_value = relation_env
    charm_state = MagicMock()
    charm_state.integrations = IntegrationsState()
    charm_state.custom_relations = [relation]
    app = App(
        container=MagicMock(),
        charm_state=charm_state,
        workload_config=MagicMock(),
        database_migration=MagicMock(),
    )
    assert app._generate_integration_environments() == expected_env


@pytest.mark.parametrize(
    "integrations, expected_vars",
    _test_integrations_env_parameters(),
)
@pytest.mark.parametrize(
    "framework, container_mock",
    [
        pytest.param("flask", "flask_container_mock", id="flask"),
        pytest.param("django", "django_container_mock", id="django"),
        pytest.param("go", "go_container_mock", id="go"),
        pytest.param("expressjs", "expressjs_container_mock", id="expressjs"),
        pytest.param("fastapi", "fastapi_container_mock", id="fastapi"),
    ],
)
def test_integrations_env(
    database_migration_mock,
    container_mock,
    integrations,
    framework,
    expected_vars,
    request,
):
    """
    arrange: prepare charmstate with integrations state.
    act: generate an app environment.
    assert: app environment generated should contain the expected env vars.
    """
    charm_state = CharmState(
        framework=framework,
        secret_key="foobar",
        is_secret_key_ready=True,
        integrations=integrations,
    )
    workload_config = create_workload_config(
        framework_name=framework,
        unit_name=f"{framework}/0",
        state_dir=pathlib.Path("/tmp/paas-charm"),
    )
    if framework == ("flask" or "django"):
        webserver = GunicornWebserver(
            webserver_config=WebserverConfig(),
            workload_config=workload_config,
            container=request.getfixturevalue(container_mock),
        )
        app = WsgiApp(
            container=request.getfixturevalue(container_mock),
            charm_state=charm_state,
            workload_config=workload_config,
            webserver=webserver,
            database_migration=database_migration_mock,
        )
    else:
        app = App(
            container=unittest.mock.MagicMock(),
            charm_state=charm_state,
            workload_config=workload_config,
            database_migration=unittest.mock.MagicMock(),
        )
    env = app.gen_environment()
    for expected_var_name, expected_env_value in expected_vars.items():
        assert expected_var_name in env
        assert env[expected_var_name] == expected_env_value


@pytest.mark.parametrize(
    "requires, expected_type",
    [
        pytest.param({}, NoneType, id="empty"),
        pytest.param(
            {
                "http-proxy": RelationMeta(
                    role=RelationRole.requires,
                    relation_name="http-proxy",
                    raw={"interface": "http_proxy", "limit": 1},
                )
            },
            PaaSHttpProxyRequirer,
            id="http_proxy",
        ),
    ],
)
def test_init_http_proxy(requires, expected_type):
    """
    arrange: Get the mock requires.
    act: Run the _init_http_proxy function.
    assert: It should return PaaSHttpProxyRequirer when there is http_proxy integration, none otherwise.
    """
    test_uuid = str(uuid.uuid4())
    with patch.object(PaaSHttpProxyRequirer, "_get_requirer_id", return_value=test_uuid):
        charm = unittest.mock.MagicMock()
        result = paas_charm.charm.PaasCharm._init_http_proxy(self=charm, requires=requires)
        assert isinstance(result, expected_type)


@pytest.mark.parametrize(
    "requires, expected_type",
    [
        pytest.param({}, NoneType, id="empty"),
        pytest.param(
            {
                "openfga": RelationMeta(
                    role=RelationRole.requires,
                    relation_name="openfga",
                    raw={"interface": "openfga", "limit": 1},
                )
            },
            OpenFGARequires,
            id="openfga",
        ),
    ],
)
def test_init_openfga(requires, expected_type):
    """
    arrange: Get the mock requires.
    act: Run the _init_openfga function.
    assert: It should return OpenfgaRequires when there is openfga integration, none otherwise.
    """
    charm = unittest.mock.MagicMock()
    result = paas_charm.charm.PaasCharm._init_openfga(self=charm, requires=requires)
    assert isinstance(result, expected_type)


def test_init_openfga_uses_application_name():
    """
    arrange: Set the charm application name and OpenFGA relation metadata.
    act: Run the _init_openfga function.
    assert: The application name should be used as the OpenFGA store name.
    """
    charm = unittest.mock.MagicMock()
    charm.app.name = "test-app"
    requires = {
        "openfga": RelationMeta(
            role=RelationRole.requires,
            relation_name="openfga",
            raw={"interface": "openfga", "limit": 1},
        )
    }

    with patch("paas_charm.charm.OpenFGARequires") as openfga_requires:
        paas_charm.charm.PaasCharm._init_openfga(self=charm, requires=requires)

    openfga_requires.assert_called_once_with(charm, "test-app")


def _test_missing_required_other_integrations_parameters():
    charm_without_relation = unittest.mock.MagicMock()
    charm_with_saml = unittest.mock.MagicMock()
    charm_with_tracing = unittest.mock.MagicMock()

    charm_state_without_relation = unittest.mock.MagicMock()
    charm_state_with_saml = unittest.mock.MagicMock()
    charm_state_with_tracing = unittest.mock.MagicMock()

    optional_saml_requires = {
        "saml": RelationMeta(
            role=RelationRole.requires,
            relation_name="saml",
            raw={"interface": "saml", "optional": True, "limit": 1},
        )
    }
    not_optional_saml_requires = {
        "saml": RelationMeta(
            role=RelationRole.requires,
            relation_name="saml",
            raw={"interface": "saml", "optional": False, "limit": 1},
        )
    }

    optional_tracing_requires = {
        "tracing": RelationMeta(
            role=RelationRole.requires,
            relation_name="tracing",
            raw={"interface": "tracing", "optional": True, "limit": 1},
        )
    }
    not_optional_tracing_requires = {
        "tracing": RelationMeta(
            role=RelationRole.requires,
            relation_name="tracing",
            raw={"interface": "tracing", "optional": False, "limit": 1},
        )
    }

    charm_with_saml._saml.return_value = True
    charm_with_tracing._tracing.return_value = True

    charm_state_with_saml.integrations.return_value.saml_parameters.return_value = True
    charm_state_with_tracing.integrations.return_value.tempo_parameters.return_value = True

    return [
        pytest.param(
            charm_with_saml,
            not_optional_saml_requires,
            charm_state_without_relation,
            "saml",
            id="missing not optional saml",
        ),
        pytest.param(
            charm_with_saml,
            optional_saml_requires,
            charm_state_without_relation,
            "",
            id="missing optional saml",
        ),
        pytest.param(
            charm_with_saml,
            not_optional_saml_requires,
            charm_state_with_saml,
            "",
            id="not missing not optional saml",
        ),
        pytest.param(
            charm_with_saml,
            optional_saml_requires,
            charm_state_with_saml,
            "",
            id="not missing optional saml",
        ),
        pytest.param(
            charm_with_tracing,
            not_optional_tracing_requires,
            charm_state_without_relation,
            "tracing",
            id="missing not optional tracing",
        ),
        pytest.param(
            charm_with_tracing,
            optional_tracing_requires,
            charm_state_without_relation,
            "",
            id="missing optional tracing",
        ),
        pytest.param(
            charm_with_tracing,
            not_optional_tracing_requires,
            charm_state_with_tracing,
            "",
            id="not missing not optional tracing",
        ),
        pytest.param(
            charm_with_tracing,
            optional_tracing_requires,
            charm_state_with_tracing,
            "",
            id="not missing optional tracing",
        ),
        pytest.param(
            charm_without_relation,
            {},
            charm_state_without_relation,
            "",
            id="no relation",
        ),
    ]


@pytest.mark.skip(reason="TODO: This test is incomplete")
@pytest.mark.parametrize(
    "mock_charm, mock_requires, mock_charm_state, expected",
    _test_missing_required_other_integrations_parameters(),
)
def test_missing_required_other_integrations(
    mock_charm, mock_requires, mock_charm_state, expected
):
    """
    arrange: Get the mock charm, requires and charm state.
    act: Run the _missing_required_other_integrations function.
    assert: integration name should be in the result only when integration is required
     and the parameters for that integration not generated.
    """
    result = paas_charm.charm.PaasCharm._missing_required_other_integrations(
        mock_charm, mock_requires, mock_charm_state
    )
    assert result == expected


@pytest.mark.parametrize(
    "charm_type, framework",
    [
        pytest.param(FlaskCharm, "flask", id="flask"),
        pytest.param(DjangoCharm, "django", id="django"),
        pytest.param(
            FastAPICharm,
            "fastapi",
            id="fastapi",
        ),
        pytest.param(GoCharm, "go", id="go"),
        pytest.param(ExpressJSCharm, "expressjs", id="expressjs"),
    ],
)
def test_smtp_relation(
    charm_type: type,
    framework: str,
    context_factory,
    framework_state_factory,
):
    """
    arrange: Integrate the charm with the smtp-integrator charm.
    act: Run all initial hooks.
    assert: The app service should have the environment variables related to smtp.
    """
    relation = testing.Relation(
        endpoint="smtp",
        interface="smtp",
        remote_app_data=SMTP_RELATION_DATA_EXAMPLE,
    )
    state_dict = framework_state_factory(charm_type)
    state_dict["relations"].append(relation)
    context = context_factory(charm_type)
    out = context.run(context.on.relation_changed(relation), testing.State(**state_dict))

    assert out.unit_status == ActiveStatus()
    service_env = out.get_container("app").plan.services[framework].environment
    assert service_env.get("SMTP_AUTH_TYPE") is None
    assert service_env["SMTP_DOMAIN"] == SMTP_RELATION_DATA_EXAMPLE["domain"]
    assert service_env["SMTP_HOST"] == SMTP_RELATION_DATA_EXAMPLE["host"]
    assert service_env["SMTP_PORT"] == SMTP_RELATION_DATA_EXAMPLE["port"]
    assert service_env["SMTP_SKIP_SSL_VERIFY"] == SMTP_RELATION_DATA_EXAMPLE["skip_ssl_verify"]
    assert service_env.get("SMTP_TRANSPORT_SECURITY") is None


@pytest.mark.parametrize(
    "charm_type",
    [
        pytest.param(FlaskCharm, id="flask"),
        pytest.param(DjangoCharm, id="django"),
        pytest.param(FastAPICharm, id="fastapi"),
        pytest.param(GoCharm, id="go"),
        pytest.param(ExpressJSCharm, id="expressjs"),
    ],
)
def test_smtp_relation_invalid_data(
    charm_type: type,
    context_factory,
    framework_state_factory,
):
    """
    arrange: Integrate the charm with an smtp-integrator sending an invalid port.
    act: Run a reconciling hook (config changed).
    assert: The charm is blocked on the SMTP relation instead of failing the hook.
    """
    relation = testing.Relation(
        endpoint="smtp",
        interface="smtp",
        remote_app_data={**SMTP_RELATION_DATA_EXAMPLE, "port": "invalid"},
    )
    state_dict = framework_state_factory(charm_type)
    state_dict["relations"].append(relation)
    context = context_factory(charm_type)
    out = context.run(context.on.config_changed(), testing.State(**state_dict))

    assert isinstance(out.unit_status, testing.BlockedStatus)
    assert "Invalid SmtpRelationData" in out.unit_status.message
    assert "port" in out.unit_status.message


@pytest.mark.parametrize(
    "charm_type, framework",
    [
        pytest.param(FlaskCharm, "flask", id="flask"),
        pytest.param(DjangoCharm, "django", id="django"),
        pytest.param(
            FastAPICharm,
            "fastapi",
            id="fastapi",
        ),
        pytest.param(GoCharm, "go", id="go"),
        pytest.param(ExpressJSCharm, "expressjs", id="expressjs"),
    ],
)
def test_smtp_not_activated(
    charm_type: type,
    framework: str,
    context_factory,
    framework_state_factory,
):
    """
    arrange: Deploy the charm without a relation to the smtp-integrator charm.
    act: Run all initial hooks.
    assert: The app service should not have the environment variables related to smtp.
    """
    context = context_factory(charm_type)
    out = context.run(
        context.on.config_changed(),
        testing.State(**framework_state_factory(charm_type)),
    )

    assert out.unit_status == ActiveStatus()
    service_env = out.get_container("app").plan.services[framework].environment
    assert service_env.get("SMTP_AUTH_TYPE") is None
    assert service_env.get("SMTP_DOMAIN") is None
    assert service_env.get("SMTP_HOST") is None
    assert service_env.get("SMTP_PORT") is None
    assert service_env.get("SMTP_SKIP_SSL_VERIFY") is None
    assert service_env.get("SMTP_TRANSPORT_SECURITY") is None


@pytest.mark.parametrize(
    "charm_type, framework",
    [
        pytest.param(FlaskCharm, "flask", id="flask"),
        pytest.param(DjangoCharm, "django", id="django"),
        pytest.param(
            FastAPICharm,
            "fastapi",
            id="fastapi",
        ),
        pytest.param(GoCharm, "go", id="go"),
        pytest.param(ExpressJSCharm, "expressjs", id="expressjs"),
    ],
)
def test_openfga_relation(
    charm_type: type,
    framework: str,
    context_factory,
    framework_state_factory,
):
    """
    arrange: Integrate the charm with the openfga charm.
    act: Run all initial hooks.
    assert: The app service should have the environment variables related to openfga.
    """
    relation = testing.Relation(
        endpoint="openfga",
        interface="openfga",
        remote_app_data=OPENFGA_RELATION_DATA_EXAMPLE,
    )
    state_dict = framework_state_factory(charm_type)
    state_dict["relations"].append(relation)
    context = context_factory(charm_type)
    out = context.run(context.on.relation_changed(relation), testing.State(**state_dict))

    assert out.unit_status == ActiveStatus()
    service_env = out.get_container("app").plan.services[framework].environment
    assert service_env["FGA_STORE_ID"] == OPENFGA_RELATION_DATA_EXAMPLE["store_id"]
    assert service_env["FGA_TOKEN"] == OPENFGA_RELATION_DATA_EXAMPLE["token"]
    assert service_env["FGA_GRPC_API_URL"] == OPENFGA_RELATION_DATA_EXAMPLE["grpc_api_url"]
    assert service_env["FGA_HTTP_API_URL"] == OPENFGA_RELATION_DATA_EXAMPLE["http_api_url"]


@pytest.mark.parametrize(
    "charm_type, framework",
    [
        pytest.param(FlaskCharm, "flask", id="flask"),
        pytest.param(DjangoCharm, "django", id="django"),
        pytest.param(
            FastAPICharm,
            "fastapi",
            id="fastapi",
        ),
        pytest.param(GoCharm, "go", id="go"),
        pytest.param(ExpressJSCharm, "expressjs", id="expressjs"),
    ],
)
def test_openfga_not_activated(
    charm_type: type,
    framework: str,
    context_factory,
    framework_state_factory,
):
    """
    arrange: Deploy the charm without a relation to the openfga charm.
    act: Run all initial hooks.
    assert: The app service should not have the environment variables related to openfga.
    """
    context = context_factory(charm_type)
    out = context.run(
        context.on.config_changed(),
        testing.State(**framework_state_factory(charm_type)),
    )

    assert out.unit_status == ActiveStatus()
    service_env = out.get_container("app").plan.services[framework].environment
    assert service_env.get("FGA_STORE_ID") is None
    assert service_env.get("FGA_TOKEN") is None
    assert service_env.get("FGA_GRPC_API_URL") is None
    assert service_env.get("FGA_HTTP_API_URL") is None


OPENSEARCH_FRAMEWORKS = [
    pytest.param(FlaskCharm, "flask", id="flask"),
    pytest.param(DjangoCharm, "django", id="django"),
    pytest.param(FastAPICharm, "fastapi", id="fastapi"),
    pytest.param(GoCharm, "go", id="go"),
    pytest.param(ExpressJSCharm, "expressjs", id="expressjs"),
]


@pytest.mark.parametrize("charm_type, framework", OPENSEARCH_FRAMEWORKS)
def test_opensearch_relation_when_ca_arrives_later(
    charm_type: type,
    framework: str,
    context_factory,
    framework_state_factory,
):
    """
    arrange: Integrate the charm with an opensearch charm whose provider has shared
        everything but the CA chain.
    act: Run the config-changed event, then the relation-changed event in which the provider
        shares the CA chain.
    assert: The charm is blocked until the CA chain arrives, then active with the opensearch
        variables.
    """
    state_dict = framework_state_factory(charm_type)
    provider_data = _opensearch_relation_data(state_dict, index=OPENSEARCH_INDEX)
    shared_before_ca = {key: value for key, value in provider_data.items() if key != "secret-tls"}
    relation = testing.Relation(
        endpoint="opensearch",
        interface="opensearch_client",
        remote_app_data=shared_before_ca,
        # OpenSearchRequires compares the provider data with the copy that it saved during the
        # previous relation-changed event, so only the CA chain is new in the next one.
        local_unit_data={"data": json.dumps(shared_before_ca)},
    )
    state_dict["relations"].append(relation)
    context = context_factory(charm_type)
    out = context.run(context.on.config_changed(), testing.State(**state_dict))

    assert out.unit_status == testing.BlockedStatus(
        "RelationDataError: OpenSearch relation data is not ready"
    )

    relation_with_ca = dataclasses.replace(
        out.get_relation(relation.id),
        remote_app_data={**shared_before_ca, "secret-tls": provider_data["secret-tls"]},
    )
    other_relations = [other for other in out.relations if other.id != relation.id]
    out = context.run(
        context.on.relation_changed(relation_with_ca),
        dataclasses.replace(out, relations=[*other_relations, relation_with_ca]),
    )

    assert out.unit_status == ActiveStatus()
    assert _opensearch_variables(out, framework) == {
        **OPENSEARCH_VARIABLES,
        "OPENSEARCH_INDEX": OPENSEARCH_INDEX,
    }


def _opensearch_ca_file(out: testing.State, context: testing.Context) -> pathlib.Path:
    """Return the host path of the CA file in the workload container filesystem.

    Args:
        out: The state after the event.
        context: The context that ran the event.

    Returns:
        The path of the CA file in the container filesystem.
    """
    return out.get_container("app").get_filesystem(context) / OPENSEARCH_TLS_CA_FILE.lstrip("/")


@pytest.mark.parametrize("charm_type, framework", OPENSEARCH_FRAMEWORKS)
def test_opensearch_relation_writes_ca_file(
    charm_type: type,
    framework: str,
    context_factory,
    framework_state_factory,
):
    """
    arrange: Integrate the charm with an opensearch charm that has shared the CA chain.
    act: Run the config-changed event.
    assert: The CA chain is written to the CA file and the workload gets the file path.
    """
    state_dict = framework_state_factory(charm_type)
    state_dict["relations"].append(
        testing.Relation(
            endpoint="opensearch",
            interface="opensearch_client",
            remote_app_data=_opensearch_relation_data(state_dict),
        )
    )
    context = context_factory(charm_type)

    out = context.run(context.on.config_changed(), testing.State(**state_dict))

    assert out.unit_status == ActiveStatus()
    assert _opensearch_variables(out, framework)["OPENSEARCH_TLS_CA_FILE"] == (
        OPENSEARCH_TLS_CA_FILE
    )
    assert _opensearch_ca_file(out, context).read_text() == OPENSEARCH_TLS_CA


@pytest.mark.parametrize("charm_type, framework", OPENSEARCH_FRAMEWORKS)
def test_opensearch_ca_rotation_rewrites_ca_file(
    charm_type: type,
    framework: str,
    context_factory,
    framework_state_factory,
):
    """
    arrange: Integrate the charm with an opensearch charm, then let the provider publish a new
        revision of the TLS secret with a rotated CA chain.
    act: Run the secret-changed event of the TLS secret.
    assert: The charm reads the new revision: the CA file and the CA variable hold the new chain.
    """
    rotated_ca = "-----BEGIN CERTIFICATE-----\nTHE ROTATED CA\n-----END CERTIFICATE-----"
    state_dict = framework_state_factory(charm_type)
    user_secret = testing.Secret(
        tracked_content={"username": OPENSEARCH_USERNAME, "password": OPENSEARCH_PASSWORD}
    )
    tls_secret = testing.Secret(
        tracked_content={"tls": "True", "tls-ca": OPENSEARCH_TLS_CA},
        latest_content={"tls": "True", "tls-ca": rotated_ca},
    )
    state_dict["secrets"].extend([user_secret, tls_secret])
    provider_data = {
        "endpoints": OPENSEARCH_ENDPOINTS,
        "secret-user": user_secret.id,
        "secret-tls": tls_secret.id,
    }
    relation = testing.Relation(
        endpoint="opensearch",
        interface="opensearch_client",
        remote_app_data=provider_data,
        local_unit_data={"data": json.dumps(provider_data)},
    )
    state_dict["relations"].append(relation)
    context = context_factory(charm_type)
    # The requirer labels the provider's secrets when it first sees them in relation-changed;
    # secret-changed events carry that label.
    tls_secret = dataclasses.replace(tls_secret, label=f"opensearch.{relation.id}.tls.secret")
    state_dict["secrets"] = [
        secret for secret in state_dict["secrets"] if secret.id != tls_secret.id
    ] + [tls_secret]

    out = context.run(context.on.secret_changed(tls_secret), testing.State(**state_dict))

    assert out.unit_status == ActiveStatus()
    assert _opensearch_variables(out, framework)["OPENSEARCH_TLS_CA"] == rotated_ca
    assert _opensearch_ca_file(out, context).read_text() == rotated_ca


@pytest.mark.parametrize("charm_type, framework", OPENSEARCH_FRAMEWORKS)
def test_opensearch_relation_broken_removes_ca_file(
    charm_type: type,
    framework: str,
    context_factory,
    framework_state_factory,
    tmp_path,
):
    """
    arrange: Integrate the charm with an opensearch charm, with the CA file already written.
    act: Run the relation-broken event.
    assert: The workload has no opensearch variables and the CA file is removed.
    """
    state_dict = framework_state_factory(charm_type)
    relation = testing.Relation(
        endpoint="opensearch",
        interface="opensearch_client",
        remote_app_data=_opensearch_relation_data(state_dict),
    )
    state_dict["relations"].append(relation)
    ca_dir = tmp_path / f"{framework}-ca"
    ca_dir.mkdir()
    (ca_dir / "opensearch-ca.pem").write_text(OPENSEARCH_TLS_CA)
    container = next(iter(state_dict["containers"]))
    state_dict["containers"] = {
        dataclasses.replace(
            container,
            mounts={
                **container.mounts,
                "paas-charm": testing.Mount(location="/tmp/paas-charm", source=ca_dir),
            },
        )
    }
    context = context_factory(charm_type)

    out = context.run(context.on.relation_broken(relation), testing.State(**state_dict))

    assert out.unit_status == ActiveStatus()
    assert not _opensearch_variables(out, framework)
    assert not (ca_dir / "opensearch-ca.pem").exists()


def test_peers_relation_departed_reconciles(context_factory, flask_base_state):
    """A departing peer should trigger normal reconciliation."""
    peer_relation = next(
        relation for relation in flask_base_state["relations"] if relation.endpoint == "peers"
    )
    context = context_factory(FlaskCharm)

    with context(
        context.on.relation_departed(peer_relation, remote_unit=1, departing_unit=1),
        testing.State(**flask_base_state),
    ) as manager:
        manager.charm._reconcile = MagicMock()

        manager.run()

        manager.charm._reconcile.assert_called_once_with()


@pytest.mark.parametrize(
    "error, expected_message",
    [
        pytest.param(
            CharmConfigInvalidError("invalid options: app-secret-key"),
            "invalid options: app-secret-key",
            id="invalid charm config",
        ),
        pytest.param(
            RelationDataError("Invalid s3 relation data.", relation="s3"),
            "Invalid s3 relation data.",
            id="invalid relation data",
        ),
    ],
)
def test_reconcile_blocks_on_invalid_data(
    context_factory, flask_base_state, error, expected_message
):
    """
    arrange: Configure readiness validation to reject charm or relation data.
    act: Reconcile the charm.
    assert: The error is translated into a blocked status instead of escaping the hook.
    """
    context = context_factory(FlaskCharm)
    with context(context.on.config_changed(), testing.State(**flask_base_state)) as manager:
        manager.charm.is_ready = MagicMock(side_effect=error)
        manager.charm._reconcile()
        assert manager.charm.unit.status == BlockedStatus(expected_message)
