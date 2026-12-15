# Plan the change (the plan and register tasks)

## plan: understand the relation and plan it (checkpoint)

### Read the implementation

| Kind | Examples | Registered in | Names come from | Spring Boot names come from |
| --- | --- | --- | --- | --- |
| Built-in relation: a `CustomRelation` subclass in `src/paas_charm/<name>.py` | `valkey`, `s3`, `saml`, `smtp`, `opensearch` | `builtin_relations` of `PaasCharm` (`src/paas_charm/charm.py`) for every framework that doesn't override it, and of `Charm` in `src/paas_charm/springboot/charm.py` for Spring Boot | `gen_environment()`, usually through a static `_generate_<name>_env` | a `Spring<Name>Relation` subclass in `springboot/charm.py` |
| Integration wired directly | `postgresql`, `mysql`, `mongodb` (`databases.py`), `rabbitmq`, `tracing`, `openfga`, `oauth`, `http-proxy`, `ingress` | `PaasCharm.__init__`, by endpoint name and interface | `generate_<x>_env` functions in `src/paas_charm/app.py` | functions in `springboot/charm.py`, assigned on `SpringBootApp` |

Facts that matter:

- `PaasCharm._init_custom_relations` sets up a built-in relation only when the charm declares its
  endpoint under `requires`. Adding a class to `PaasCharm.builtin_relations` changes nothing for
  charms without the endpoint. A declared endpoint without a registered class silently does
  nothing.
- The `CustomRelation` contract, in `src/paas_charm/relations.py`:
  - `setup(on_change)` wires the events. `on_change(rerun_migrations=True)` reruns migrations.
  - `ensure_ready()` raises `RelationDataError` while the relation exists but isn't usable. The
    charm then stops the workload, and is blocked with the error message.
  - `gen_environment()` never raises.
- Relation variables have no framework prefix, so every generic framework gets the same names, such
  as `OPENSEARCH_ENDPOINTS`. Only configuration options get prefixes, such as `FLASK_` or `APP_`.
- A built-in relation that needs settings from the charm author reads them in `setup` with
  `read_paas_config().<section>`. The section's model is in `src/paas_charm/paas_config.py`.
  Without the section, it raises `PaasConfigError`, and the charm fails to start.

Note the interface and the requirer library (a charm library or a PyPI package), the variables,
which provider fields are optional, whether several relations are supported, the settings, the
events that rerun migrations, the secrets and TLS material passed on, and which frameworks register
the relation (from the progress check).

Run the relation's unit tests: `tests/unit/general/test_<name>.py`, plus
`tests/unit/general/test_paas_config.py` if it has settings. Stop if there's no implementation, or
if the tests fail. `tox -e unit` needs sudo; without it, run pytest directly as "Without sudo" in
`references/task-checks.md` shows.

### Check the sample apps' endpoints

The progress check looks for the plan's `endpoint` in each sample app, or for `/<relation>/status`
before there's a plan. When it shows `App endpoint: no` for a target, read that app's source before
you plan a new endpoint. The app's directory is in the progress check's details. Search it for the
relation's variables or Spring Boot properties and for the client code that uses them, then read
the routes that call that code. An app may serve the relation on another path already, such as
`/send_mail` for SMTP.

- If the apps that use the relation serve it on the same path, make that path the plan's
  `endpoint`, then run the progress check again.
- If their paths differ, show them to the user, and ask which path to plan.
- If no app uses the relation, plan `/<relation>/status`.

### Research the client libraries

Start one worker per ecosystem that the targets need, in parallel, with `references/worker.md` and
`references/task-library.md`: Python (Flask, Django, FastAPI, flask-minimal), Go (Go), Node
(ExpressJS) and Java (Spring Boot). Skip the frameworks that have the endpoint already. Give each
worker the relation, the names that the charm sets and the provider's server version. Check their
evidence, then decide. Compare their `provisioning` reports, which depend on the provider and not
the ecosystem, settle any difference, and write the result in the plan's `provider.provisioning`.

### Choose the provider

Read the provider's Charmhub page and documentation:

- Channels: prefer stable. The Kubernetes variant may only have edge, as `opensearch-k8s` does,
  while the machine charm has stable.
- The base, `trust`, and companions such as `self-signed-certificates` for TLS.
- Resource needs, and host requirements such as kernel settings. Write the settings that the
  charm checks, with their limits, in the plan's `provider.host_settings`, from the charm's
  documentation; the host setup script sets those and no others.

### Choose the pilot

Pick the target that's easiest to implement. It's usually Flask, which has one `app.py` with other
status routes, `/env` to check the variables, `requirements.txt` and mature Python clients. The
pilot's worker runs first, the user reviews its work, and the other framework workers get it as
their reference. Leave `pilot` empty when there's only one target, or when a generic target has a
reviewed implementation already; pass that one as the reference instead.

### Advise the charm-level tests

The relation's own module (`tests/unit/general/test_<name>.py`) and `test_paas_config.py` already
test the relation class and its settings, and the charm wiring that every built-in relation shares
is tested once, through other relations. Don't plan a new test per framework for what those cover.
Instead:

1. Read the parametrized tests that list relations in `tests/unit/general/test_integrations.py`,
   and propose a new case in each one that fits:
   - `test_custom_relation_environments` for a built-in relation: the `_generate_<name>_env`
     output, with and without the optional provider fields.
   - `test_generate_integration_environments` for a wired relation: its `IntegrationsState` field.
2. Read the relation's own tests and `TestXxxConfig` in `test_paas_config.py`, and propose the
   missing cases there as new parameters, such as an empty value or a misspelled key.
3. Propose a new test only for a behavior that is special to the relation and that no other test
   covers, such as a provider that shares its CA after the credentials. Say why no existing test
   covers it.
4. Spring Boot, when it's a target: its test file has no relation-common tests, so propose the
   Spring Boot tests that cover the same things as the generic entries, as section 2 of
   `references/task-charm-tests.md` describes: the properties (`test_<relation>_environment` and
   a case in `test_integration_mappers_without_relation_data`), a ready relation through the charm
   (`test_<relation>_integration`), and each `behavior` entry. Leave out the ones that the file
   has already.

Write the list in the plan's `charm_tests`, one entry per case: the test as `<file>::<function>`,
the `id` of a new parameter, or `behavior` for a new test. Show it with the plan, and ask the user
to approve it. The `charm-tests` task is done when every entry is in the tree.

### Write the plan file

Write `build/relation-example/<relation>.yaml`; git ignores `build/`. Workers read it. The progress
check reads `base`, `frameworks`, `endpoint`, `pilot`, `pypi_requirer`, `provider.host_setup`,
`charm_tests` and `juju_test.module` from it. For example:

```yaml
relation: opensearch
interface: opensearch_client
base: upstream/main
kind: built-in               # built-in or wired
class: OpenSearchRelation    # for a built-in relation
limit: 1                     # null when the relation supports several
endpoint: /opensearch/status
charm_lib: null              # "<lib>:<version>" when the example charms need a charm library
pypi_requirer: null          # "<name>==<version>" when the requirer library is a PyPI package
variables:                   # what the charm sets for the generic frameworks
  OPENSEARCH_ENDPOINTS: comma-separated host:port pairs
  OPENSEARCH_TLS_CA: the PEM of the CA; optional
paas_config: |               # the default section; null when the relation has no settings
  relations:                 # relation settings go under the top-level relations key
    opensearch:
      extra-user-roles: admin
check: count the documents of the index in OPENSEARCH_INDEX
provider:
  charm: opensearch
  channel: 2/stable
  base: ubuntu@22.04
  runs_on: lxd               # k8s, lxd, pod or host
  companions: [self-signed-certificates 1/stable]
  fixture: opensearch_app
  provisioning: []           # resources the juju test creates on the provider before the assert
  host_setup: opensearch-host-setup.sh   # null when none
  host_settings:             # the kernel settings and limits that the provider checks; {} when none
    vm.max_map_count: ">= 262144"
    vm.swappiness: "<= 1"
pilot: flask
frameworks:                  # one entry per target
  flask:
    client: opensearch-py==3.1.0
    paas_config: |           # overrides the default section
      relations:
        opensearch:
          extra-user-roles: admin
    notes: ""
  springboot:
    client: org.opensearch.client:spring-data-opensearch-starter:1.8.1
    properties:              # the Spring Boot properties that the charm sets
      opensearch.uris: https URIs from the endpoints
charm_tests:                 # approved by the user; see "Advise the charm-level tests"
  - test: tests/unit/general/test_integrations.py::test_custom_relation_environments
    id: OpenSearch
  - test: tests/unit/general/test_paas_config.py::test_invalid_config
    id: misspelled key
  - test: tests/unit/general/test_integrations.py::test_opensearch_relation_when_ca_arrives_later
    behavior: the provider shares the CA after the credentials
  - test: tests/unit/springboot/test_integrations.py::test_opensearch_environment
    behavior: the Spring properties from full relation data
  - test: tests/unit/springboot/test_integrations.py::test_opensearch_integration
    behavior: a ready relation sets exactly the Spring properties
  - test: tests/unit/springboot/test_integrations.py::test_opensearch_integration_when_ca_arrives_later
    behavior: the provider shares the CA after the credentials
juju_test:
  module: tests/integration/integrations/test_opensearch.py
  juju4: false               # true to add the module to the Juju 4 suite in spread.yaml
```

`check` is the operation that the sample app's status endpoint runs to prove the relation
works. When the provider exposes a read, it's a read, as for `opensearch` above. Otherwise it's a
write, such as `set then get a key` for Valkey, `put then get an object` for S3, `publish then
consume a message` for RabbitMQ, or a message that the relay accepts for SMTP. Keep it one small
operation that reruns safely with the same key, object or message.

### Present the plan

Show one row per framework. Below the table, give the provider, its channel and companions, any
host setup, and the `charm_tests` list with one line per case. Ask the user to approve it as your harness note says.

| Framework | Registration change | Variables or properties | Client library and version | Endpoint | `paas-config.yaml` section |
| --- | --- | --- | --- | --- | --- |

When the user approves, run `check_progress.py --relation <relation> --mark plan`.

## register: register the relation (checkpoint)

Skip this task when every generic target registers the relation, or when it's wired directly.
Otherwise, propose the change and wait for the user to agree, because it changes what paas-charm
ships:

- Add the class to `PaasCharm.builtin_relations` in `src/paas_charm/charm.py`. Charms that don't
  declare the endpoint aren't affected.
- Update the generic list in `tests/unit/springboot/test_charm.py::test_builtin_relations`, which
  asserts both lists. Spring Boot's own list belongs to the springboot worker.
- If the requirer library is a PyPI package, add it identically to the root `pyproject.toml` and to
  every `examples/*/charm/pyproject.toml`, because
  `tests/unit/general/test_example_dependencies.py` checks that they match. Then run `uv lock` in
  the root and in each example charm's directory.

Make these changes before you start workers, because the files are shared. Then run `tox -e unit`.
It checks your change, and it refreshes `.tox/unit` and the charm libraries, which workers use to
run single test files. If tox fails in `sudo snap install charmcraft` because the Snap Store is
unavailable, follow "Snap Store unavailable" in `SKILL.md`. If tox can't use sudo, follow "Without sudo" in
`references/task-checks.md`.
