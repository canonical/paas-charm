# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.
import json
import logging
import os
import ssl
from urllib.parse import urlparse

import urllib3
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, HTTPException
from fastapi.templating import Jinja2Templates
from fastapi_mail import ConnectionConfig, FastMail, MessageSchema, MessageType
from fastapi_mail.errors import ConnectionErrors
from metrics import metrics_lifespan
from openfga_sdk import ClientConfiguration
from openfga_sdk.credentials import CredentialConfiguration, Credentials
from openfga_sdk.sync import OpenFgaClient
from opensearchpy import OpenSearch
from opentelemetry import metrics as otel_metrics
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import get_tracer_provider, set_tracer_provider
from sqlalchemy import Column, Integer, String, create_engine, inspect
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import scoped_session, sessionmaker
from starlette.config import Config
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

# The relation asks the provider for the index, but the sample app decides it itself.
OPENSEARCH_INDEX = "fastapi-k8s"

conf = ConnectionConfig(
    MAIL_USERNAME=f'{os.environ.get("SMTP_USER")}@{os.environ.get("SMTP_DOMAIN")}',
    MAIL_PASSWORD=os.environ.get("SMTP_PASSWORD", ""),
    MAIL_FROM="tester@example.com",
    MAIL_PORT=os.environ.get("SMTP_PORT", 0),
    MAIL_SERVER=os.environ.get("SMTP_HOST", ""),
    MAIL_FROM_NAME="Desired Name",
    MAIL_STARTTLS=True if os.environ.get("SMTP_TRANSPORT_SECURITY") == "starttls" else False,
    MAIL_SSL_TLS=True if os.environ.get("SMTP_TRANSPORT_SECURITY") == "tls" else False,
    USE_CREDENTIALS=True if os.environ.get("SMTP_PASSWORD", None) else False,
    VALIDATE_CERTS=(
        True if os.environ.get("SMTP_TRANSPORT_SECURITY") in ("starttls", "tls") else False
    ),
)

templates = Jinja2Templates(directory="templates")
parsed_url = urlparse(os.getenv("APP_BASE_URL", ""))
path_prefix = parsed_url.path.strip("/")
root_path = f"/{path_prefix}" if path_prefix else ""
app = FastAPI(root_path=root_path, lifespan=metrics_lifespan)
app.add_middleware(SessionMiddleware, secret_key=os.environ.get("APP_SECRET_KEY"))
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")

set_tracer_provider(TracerProvider())
get_tracer_provider().add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))

otel_metrics.set_meter_provider(MeterProvider(metric_readers=[PrometheusMetricReader()]))

FastAPIInstrumentor.instrument_app(app)
tracer = trace.get_tracer(__name__)

engine = create_engine(os.environ["POSTGRESQL_DB_CONNECT_STRING"], echo=True)

Session = scoped_session(sessionmaker(bind=engine))

Base = declarative_base()
config = Config(env_prefix="APP_")
oauth = OAuth(config)

oauth.register(
    name="oidc",
    # We are doing this to avoid SSL verification issues in tests.
    # If you don't need to disable SSL verification, no need to set `client_kwargs`,
    # It will be read from APP_OIDC_CLIENT_KWARGS env argument automatically.
    client_kwargs={**json.loads(os.getenv("APP_OIDC_CLIENT_KWARGS", "{}")), "verify": False},
    jwks_uri=os.getenv("APP_OIDC_JWKS_URL"),
)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(80), unique=True, nullable=False)
    password = Column(String(256), nullable=False)


@app.get("/profile")
async def homepage(request: Request):
    user = request.session.get("user")
    return templates.TemplateResponse(request=request, name="profile.html", context={"user": user})


@app.get("/login")
async def login(request: Request):
    # Build redirect_uri from the charm-injected APP_BASE_URL env var rather
    # than request.url_for(), which reads the Host header and is therefore
    # tainted by attacker-controlled input in Starlette < 1.0.1.
    # request.scope["path"] is set by the ASGI server and cannot be
    # manipulated via the Host header; APP_BASE_URL is even safer as it is
    # fully controlled by the operator/charm, not the incoming request.
    base_url = os.getenv("APP_BASE_URL", "").rstrip("/")
    callback_path = os.getenv("APP_OIDC_REDIRECT_PATH", "/callback")
    redirect_uri = f"{base_url}{callback_path}"
    return await oauth.oidc.authorize_redirect(request, redirect_uri)


@app.get(os.getenv("APP_OIDC_REDIRECT_PATH", "/callback"))
async def callback(request: Request):
    token = await oauth.oidc.authorize_access_token(request)
    user = token.get("userinfo")
    if user:
        request.session["user"] = user
    return RedirectResponse(url="profile")


@app.get("/logout")
async def logout(request: Request):
    request.session.pop("user", None)
    return RedirectResponse(url="/")


@app.get("/")
async def root():
    with tracer.start_as_current_span("custom-span"):
        return "Hello, World!"


@app.get("/env/user-defined-config")
async def user_defined_config():
    return os.getenv("APP_USER_DEFINED_CONFIG", None)


@app.get("/send_mail")
async def simple_send() -> JSONResponse:
    try:
        message = MessageSchema(
            subject="hello",
            recipients=["test@example.com"],
            body="Hello world!",
            subtype=MessageType.plain,
        )

        fm = FastMail(conf)
        await fm.send_message(message)
        return "Sent"
    except ConnectionErrors as e:
        return f"Failed to send mail: {e}"


@app.get("/openfga/list-authorization-models")
def list_authorization_models():
    try:
        configuration = ClientConfiguration(
            api_url=os.environ["FGA_HTTP_API_URL"],
            store_id=os.environ["FGA_STORE_ID"],
            credentials=Credentials(
                method="api_token",
                configuration=CredentialConfiguration(api_token=os.environ["FGA_TOKEN"]),
            ),
        )
        fga_client = OpenFgaClient(configuration)
        fga_client.read_authorization_models()
        return "Listed authorization models"
    except urllib3.exceptions.HTTPError as e:
        return f"Failed reaching OpenFGA server: {e}"
    except Exception as e:
        return f"Failed to list authorization models: {e}"


def get_opensearch_client() -> OpenSearch:
    """Get opensearch client."""
    hosts = []
    for endpoint in os.environ["OPENSEARCH_ENDPOINTS"].split(","):
        host, _, port = endpoint.strip().partition(":")
        hosts.append({"host": host, "port": int(port)})
    return OpenSearch(
        hosts=hosts,
        http_auth=(os.environ["OPENSEARCH_USERNAME"], os.environ["OPENSEARCH_PASSWORD"]),
        use_ssl=True,
        ssl_context=ssl.create_default_context(cadata=os.environ["OPENSEARCH_TLS_CA"]),
    )


@app.get("/opensearch/status")
def opensearch_status():
    """OpenSearch status endpoint."""
    if "OPENSEARCH_ENDPOINTS" not in os.environ:
        return PlainTextResponse("FAILURE", status_code=500)
    try:
        client = get_opensearch_client()
        if not client.indices.exists(index=OPENSEARCH_INDEX):
            try:
                client.indices.create(index=OPENSEARCH_INDEX)
            except Exception:
                # Another unit may have created the index at the same time.
                if not client.indices.exists(index=OPENSEARCH_INDEX):
                    raise
        client.count(index=OPENSEARCH_INDEX)
        return PlainTextResponse("SUCCESS")
    except Exception:
        logging.exception("Error querying opensearch")
        return PlainTextResponse("FAILURE", status_code=500)


@app.get("/boom")
async def boom():
    raise RuntimeError("intentional error for log testing")


@app.get("/table/{table}")
def test_table(table: str):
    if inspect(engine).has_table(table):
        return "SUCCESS"
    else:
        raise HTTPException(status_code=404, detail="Table not found")
