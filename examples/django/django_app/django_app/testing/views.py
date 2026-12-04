# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

import logging
import os
import ssl
import time

import urllib3
from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.http import HttpResponse, JsonResponse
from openfga_sdk import ClientConfiguration
from openfga_sdk.credentials import CredentialConfiguration, Credentials
from openfga_sdk.sync import OpenFgaClient
from opensearchpy import OpenSearch
from opentelemetry import trace

tracer = trace.get_tracer(__name__)


from authlib.integrations.django_client import OAuth
from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.shortcuts import redirect, render
from django.urls import reverse

oauth = OAuth()
# When I define `jwks_uri` in `settings.py` it doesn't accept it.
# Acts like it has not been defined.
oauth.register(name="oidc", jwks_uri=os.getenv("DJANGO_OIDC_JWKS_URL"))

# The relation asks the provider for the index, but the sample app decides it itself.
OPENSEARCH_INDEX = "django-k8s"


def auth_logout(request):
    request.session.pop("user", None)
    return redirect("/")


def profile(request):
    user = request.session.get("user")
    return render(request, "profile.html", context={"user": user})


def auth_login(request):
    return oauth.oidc.authorize_redirect(request, reverse("callback"))


def callback(request):
    token = oauth.oidc.authorize_access_token(request)
    request.session["user"] = token["userinfo"]
    return redirect(reverse("profile"))


def send_mail(request):
    try:
        if request.method == "GET":
            with get_connection(
                host=settings.EMAIL_HOST,
                port=settings.EMAIL_PORT,
                username=(
                    settings.EMAIL_HOST_USER
                    if settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL
                    else None
                ),
                password=(
                    settings.EMAIL_HOST_PASSWORD
                    if settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL
                    else None
                ),
                use_tls=settings.EMAIL_USE_TLS,
            ) as connection:
                subject = "hello"
                email_from = "tester@example.com"
                recipient_list = ["test@example.com"]
                message = "Hello world!"
                EmailMessage(
                    subject, message, email_from, recipient_list, connection=connection
                ).send()

        return HttpResponse("Sent")
    except Exception as e:
        return HttpResponse(f"Failed to send information: {e}")


def list_authorization_models(request):
    try:
        if request.method == "GET":
            configuration = ClientConfiguration(
                api_url=settings.FGA_HTTP_API_URL,
                store_id=settings.FGA_STORE_ID,
                credentials=Credentials(
                    method="api_token",
                    configuration=CredentialConfiguration(api_token=settings.FGA_TOKEN),
                ),
            )
            fga_client = OpenFgaClient(configuration)
            fga_client.read_authorization_models()
            return HttpResponse("Listed authorization models")
    except urllib3.exceptions.HTTPError as e:
        return HttpResponse(f"Failed reaching OpenFGA server: {e}")
    except Exception as e:
        return HttpResponse(f"Failed to list authorization models: {e}")


def get_opensearch_client():
    if "OPENSEARCH_ENDPOINTS" not in os.environ:
        return None
    hosts = []
    for endpoint in os.environ["OPENSEARCH_ENDPOINTS"].split(","):
        host, _, port = endpoint.strip().partition(":")
        hosts.append({"host": host, "port": int(port)})
    return OpenSearch(
        hosts=hosts,
        http_auth=(
            os.environ["OPENSEARCH_USERNAME"],
            os.environ["OPENSEARCH_PASSWORD"],
        ),
        use_ssl=True,
        ssl_context=ssl.create_default_context(cadata=os.environ["OPENSEARCH_TLS_CA"]),
    )


def opensearch_status(request):
    client = get_opensearch_client()
    if client:
        try:
            if not client.indices.exists(index=OPENSEARCH_INDEX):
                try:
                    client.indices.create(index=OPENSEARCH_INDEX)
                except Exception:
                    # Another unit may have created the index at the same time.
                    if not client.indices.exists(index=OPENSEARCH_INDEX):
                        raise
            client.count(index=OPENSEARCH_INDEX)
            return HttpResponse("SUCCESS")
        except Exception:
            logging.exception("Error querying opensearch")
    return HttpResponse("FAILURE", status=500)


def environ(request):
    return JsonResponse(dict(os.environ))


def user_count(request):
    return JsonResponse(User.objects.count(), safe=False)


def get_settings(request, name):
    if hasattr(settings, name):
        return JsonResponse(getattr(settings, name), safe=False)
    else:
        return JsonResponse({"error": f"settings {name!r} not found"}, status=404)


def hello_world(request):
    # Create a custom span
    with tracer.start_as_current_span("custom-span"):
        print("Hello, World!!!")
    return HttpResponse("Hello, World!")


def sleep(request):
    duration = request.GET.get("duration")
    time.sleep(int(duration))
    return HttpResponse()


def login(request):
    user = authenticate(username=request.GET.get("username"), password=request.GET.get("password"))
    if user is not None:
        return HttpResponse(status=200)
    else:
        return HttpResponse(status=403)
