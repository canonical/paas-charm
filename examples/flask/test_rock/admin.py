# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Password-protected admin application for the multiple-ingress example."""

import hmac
import os

from flask import Flask, Response, request

app = Flask(__name__)


@app.route("/")
def admin_view() -> Response:
    """Return the admin view after validating HTTP Basic credentials.

    Returns:
        The admin view or an authentication challenge.
    """
    authentication = request.authorization
    password = os.environ.get("ADMIN_PASSWORD")
    if (
        not password
        or authentication is None
        or authentication.type != "basic"
        or not hmac.compare_digest((authentication.username or "").encode(), b"admin")
        or not hmac.compare_digest((authentication.password or "").encode(), password.encode())
    ):
        return Response(
            "Authentication required\n",
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="admin"'},
        )
    return Response("Admin view\n", content_type="text/plain")
