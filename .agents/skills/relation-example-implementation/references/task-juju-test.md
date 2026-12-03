# Task: the Juju-level test module

Write the Juju-level test that deploys each target framework's example charm and sample app with a
real provider, relates them, and checks that the app can use the provider. The VM task runs it
later. Here, you write it.

Paths that you may edit: `tests/integration/integrations/test_<relation>.py`,
`tests/integration/integrations/conftest.py`, `spread.yaml`, and a host setup script at the
repository root.

Attempt limit: 2 failed attempts at the same failure, then return `blocked` (`worker.md`). The main agent counts the attempts across workers and stops after 10.

## 1. The test module

Use `tests/integration/integrations/test_<relation>.py`, with `_` instead of `-`. If the module
exists, add the new frameworks to its parametrization. The fixture and port of each framework are
in its card, `<skill-dir>/references/frameworks/<framework>.md`. `<endpoint>` is the plan's
`endpoint`. Use this shape:

```python
import time

import jubilant
import pytest
import requests

from tests.integration.helpers import relation_exists
from tests.integration.types import App

STATUS_TIMEOUT = 10 * 60


def _get_status_when_ready(
    juju: jubilant.Juju, app_name: str, port: int
) -> requests.Response | None:
    """Poll the app's status endpoint until it answers SUCCESS, and return the last response."""
    deadline = time.monotonic() + STATUS_TIMEOUT
    response = None
    while time.monotonic() < deadline:
        address = juju.status().apps[app_name].units[f"{app_name}/0"].address
        try:
            response = requests.get(f"http://{address}:{port}<endpoint>", timeout=10)
        except requests.RequestException:
            response = None
        else:
            if response.status_code == 200 and response.text == "SUCCESS":
                return response
        time.sleep(10)
    return response


@pytest.mark.parametrize(
    "app_fixture, port",
    [
        ("flask_app", 8000),
        ("django_app", 8000),
        ("fastapi_app", 8000),
        ("go_app", 8080),
        ("expressjs_app", 8080),
        ("spring_boot_app", 8080),
    ],
)
def test_<relation>_integration(
    juju: jubilant.Juju,
    app_fixture: str,
    port: int,
    request: pytest.FixtureRequest,
    <provider>_app: App,
):
    """
    arrange: deploy the 12-factor charm and the provider.
    act: integrate the charm with the provider.
    assert: the application can use the provider.
    """
    app = request.getfixturevalue(app_fixture)
    try:
        juju.integrate(f"{app.name}:<relation>", <provider>_app.name)
        juju.wait(
            lambda status: relation_exists(status, app.name, "<relation>", <provider>_app.name),
            timeout=10 * 60,
            delay=10,
        )
        response = _get_status_when_ready(juju, app.name, port)
        assert response is not None, f"{app.name} didn't answer on <endpoint>"
        assert response.status_code == 200
        assert response.text == "SUCCESS"
    finally:
        juju.remove_relation(app.name, <provider>_app.name)
```

Why each part is there:

- `request.getfixturevalue` deploys only the case's app. App fixtures are module-scoped, so each
  app is deployed once per module.
- The wait for `relation_exists` only shows that Juju created the relation. The app stays active
  from before, and the charm gets the provider's data later: a provider in another controller,
  such as a machine charm on LXD, can run its relation hooks only at its next `update-status`
  hook, up to 5 minutes later.
- `_get_status_when_ready` polls for up to 10 minutes, and reads the unit's address on every try.
  While the data arrives in steps, the charm stops the workload, so requests are refused, then
  restarts it with the new environment. Spring Boot takes about 12 seconds to start. A single
  request with retries, such as `session_with_retry` with about 2.5 minutes of retries, fails
  whenever the provider is late.
- Every case runs the same asserts on the status endpoint. Don't add framework-specific asserts,
  such as a branch on `app_fixture` or a check of `/env`, `/environ` or Spring Boot properties.
  The charm-level tests check each framework's variables and properties. If the module has
  framework-specific asserts already, return `needs-decision` with them.
- `finally: juju.remove_relation(...)` lets the next case, and reruns that keep their models, start
  clean.

Fixtures: app fixtures are in `tests/integration/conftest.py`, and
`tests/integration/integrations/conftest.py` replaces `fastapi_app`, `go_app`, `expressjs_app` and
`flask_minimal_app` for its directory. Helpers such as `relation_exists`,
`jubilant_temp_controller`, `inject_venv` and `inject_charm_config` are in
`tests/integration/helpers.py`.

## 2. The provider fixture

Reuse the plan's fixture from `tests/integration/integrations/conftest.py` if it exists. Otherwise,
add one there with module scope, next to similar fixtures. The plan gives the provider's charm,
channel, base, companions and host setup.

The plan's `provider.provisioning` lists the resources that the provider doesn't create when the
relation is made, such as a table, a bucket or a topic. The test creates each one on the provider
side before the assertion, in the fixture or in a step after `juju.integrate`, so the status
endpoint doesn't fail on a missing resource. If the list is empty, add nothing. Return
`needs-decision` when the plan has no `provisioning` field.

| Provider runs as | Fixtures to copy | How |
| --- | --- | --- |
| Kubernetes charm in the same model | `valkey_app`, `mysql_app`, `mongodb_app`, `rabbitmq_k8s_app`, `openfga_server_app` | `juju.deploy(...)`, skipped when `juju.status().apps.get(name)` exists already |
| Machine charm on LXD | `rabbitmq_server_app`, `http_proxy_app`, `opensearch_app` | see below |
| Plain Kubernetes pod | `mailcatcher` (SMTP), and SimpleSAMLphp in `tests/integration/springboot/conftest.py` | the Kubernetes Python client |
| Service on the host | MicroCeph for S3 (`s3-installation.sh`) | a `PRE_SCRIPT` (section 3) |

For a machine charm on LXD, depend on the `lxd_controller` and `lxd_model` fixtures. They're
session-scoped, and only visible under `tests/integration/integrations/`: `lxd_controller`
bootstraps the `localhost` LXD controller if needed, and `lxd_model` creates a model with the same
name as the Kubernetes model. This fixture deploys OpenSearch with TLS:

```python
@pytest.fixture(scope="module", name="opensearch_app")
def deploy_opensearch_fixture(juju: jubilant.Juju, lxd_controller, lxd_model) -> App:
    """Deploy the OpenSearch machine charm with TLS, and consume its client endpoint."""
    opensearch = "opensearch"
    with jubilant_temp_controller(juju, lxd_controller, lxd_model):
        if juju.status().apps.get(opensearch):
            logger.info("opensearch already deployed")
        else:
            juju.deploy("self-signed-certificates", channel="1/stable")
            juju.deploy(opensearch, channel="2/stable", base="ubuntu@22.04")
            juju.integrate(opensearch, "self-signed-certificates")
            juju.cli("offer", f"{opensearch}:opensearch-client", include_model=False)
            juju.wait(
                lambda status: jubilant.all_active(status, opensearch, "self-signed-certificates"),
                timeout=20 * 60,
                delay=10,
            )
    if opensearch not in juju.status().app_endpoints:
        offer_name = f"{lxd_controller}:admin/{lxd_model}.{opensearch}"
        juju.cli("consume", offer_name, include_model=False)
    return App(opensearch)
```

The fixture branches on whether the provider exists already:

- When it doesn't, deploy it with the plan's charm, channel, base and companions, offer its
  endpoint, and wait until it's active, with a generous timeout: OpenSearch takes up to 20
  minutes. Deploy options that the plan doesn't give, such as charm config, stay out.
- When it does, return it without waiting. A provider can be `blocked` for reasons that don't
  affect the test: a single OpenSearch node reports unassigned replica shards once an index
  exists. A wait on every call hangs every rerun that keeps its model, such as the VM task's
  `--reuse-model` runs.
- Consume the offer only when it isn't under SAAS yet (`status.app_endpoints`). Apps then
  integrate with it like a local app.

## 3. Host setup and spread.yaml

If the plan's `provider.host_settings` lists kernel settings, such as OpenSearch's
`vm.max_map_count` and `vm.swappiness` for its LXD containers, or the provider needs a service on
the host:

1. Add `<relation>-host-setup.sh` at the repository root. For kernel settings, it sets exactly the
   plan's settings, each only when the host's value doesn't meet the plan's limit, with
   `sysctl -w` and no file under `/etc/sysctl.d`. This one is for OpenSearch:

   ```bash
   #!/bin/bash
   # Copyright 2026 Canonical Ltd.
   # See LICENSE file for licensing details.

   # The OpenSearch machine charm checks these kernel settings. Its LXD containers share them with
   # the host, so the charm can't set them itself.

   set -euo pipefail

   if [ "$(sysctl -n vm.max_map_count)" -lt 262144 ]; then
       sudo sysctl -w vm.max_map_count=262144
   fi
   if [ "$(sysctl -n vm.swappiness)" -gt 1 ]; then
       sudo sysctl -w vm.swappiness=0
   fi
   ```

   The conditions keep higher host defaults: Ubuntu 24.04 sets `vm.max_map_count` to 1048576.
2. Register it for the module's Spread task:

   ```yaml
   integration-suites:
     tests/integration-juju3/:
       environment:
         PRE_SCRIPT/integrations_test_<relation>: <relation>-host-setup.sh
   ```

   The task name is the module path below `tests/integration/`, with `_` for `/` and no `.py`.

CI discovers new modules, so the workflow doesn't change. Add the module to the Juju 4 suite's
`MODULE/...` list only if the plan's `juju_test.juju4` is true.

## 4. Check

- If `.tox/lint` exists, run `.tox/lint/bin/black --check` and `.tox/lint/bin/pflake8` on the
  Python files that you changed. `pflake8` reads the repository's flake8 settings from
  `pyproject.toml`; plain `flake8` ignores them and reports lines over 79 characters.
  `conftest.py` has some messages already: compare with the same command on
  `git show HEAD:tests/integration/integrations/conftest.py`, and report only the new ones.
- tox runs neither pylint nor flake8 on `tests/integration`, because it has no `__init__.py`. So
  `# pylint: disable` comments have no effect there, and the module needs none.
- `bash -n <script>` for a host setup script.
- `python3 <skill-dir>/scripts/check_progress.py --relation <relation>`: the `juju-test` task must be
  `done`.

## Report

- `tests`: for each test, its ID, its frameworks, and the arrange, act and assert lines of its
  docstring.
- `fixture`: the provider fixture, new or reused.
- `provisioning`: how the test creates each resource from the plan's `provider.provisioning`.
- `pre_script`: the host setup script, if any.
