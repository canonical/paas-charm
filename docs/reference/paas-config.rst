.. meta::
   :description: Technical details about the optional paas-config.yaml configuration file used by 12-factor app charms.

.. _ref_paas_config:

paas-config.yaml
================

The ``paas-config.yaml`` file is an optional configuration file that charm developers
can include in their charm to customize runtime behavior of 12-factor app charms.

When used, the ``paas-config.yaml`` file must be placed in the charm root directory
alongside your ``charmcraft.yaml`` file and included in the packed charm file.
For packaging with the ``uv`` plugin, see
:doc:`the packaging instructions </how-to/uv-migration>`.
The file and all of its keys are optional. Omitted settings use the defaults of the
selected framework.
This file is distinct from charm configuration options managed through ``juju config``.

File structure
--------------

The ``paas-config.yaml`` file uses YAML format and follows a structured schema.
It supports generic application settings in addition to the
``prometheus``, ``framework_logging_format``, ``config``, ``relations``, and ``env`` top-level keys.

Application settings
--------------------

Use the following keys to configure the framework server and its metrics endpoint:

.. list-table::
   :header-rows: 1

   * - Key
     - Type
     - Default
     - Description
   * - ``port``
     - Integer
     - Framework-specific
     - Port on which the application server listens.
   * - ``metrics-port``
     - Integer
     - Framework-specific
     - Port on which the workload serves metrics.
   * - ``metrics-path``
     - String
     - Framework-specific
     - Absolute HTTP path on which the workload serves metrics.

For example:

.. code-block:: yaml

    port: 8080
    metrics-port: 8080
    metrics-path: /metrics

Ports must be between 1 and 65535. When Charmcraft builds the project, it requires
``metrics-path`` to be a slash-prefixed RFC 3986 HTTP path. ``paas-charm`` treats the
packaged value as a string and does not repeat this build-time validation at runtime.
These values are packaged with the charm and cannot be changed with ``juju config``.
Omitted values use the framework defaults.

The default application port is ``8000`` for Flask, Django, and FastAPI, and ``8080`` for
ExpressJS, Go, and Spring Boot. The resolved port is always written to the
workload environment when the framework uses an application port environment variable:
``PORT`` for ExpressJS and Go, ``UVICORN_PORT`` for FastAPI, and ``SERVER_PORT`` for
Spring Boot. Flask and Django configure the port directly in Gunicorn instead.

The charm always passes the resolved ``metrics-port`` and ``metrics-path`` values to the workload.
Workload code is responsible for consuming this configuration and exposing the corresponding
endpoint. Flask and Django receive framework-prefixed
``METRICS_PORT`` and ``METRICS_PATH`` variables. FastAPI, ExpressJS, and Go receive variables
without framework prefixes. Spring Boot receives native ``management.*`` properties.

Flask and Django default to ``9102`` and ``/metrics``. FastAPI defaults to ``8000`` and
``/metrics``. Go defaults to ``8080`` and ``/metrics``. ExpressJS defaults to ``9464``
and ``/metrics``. Spring Boot defaults to ``8080`` and ``/actuator/prometheus``.

.. note::

    For Flask and Django, the statsd exporter port is not changed by ``metrics-port``.

The charm publishes a Prometheus scrape job for the resolved ``metrics-port`` and ``metrics-path``.
Additional scrape jobs can be configured independently under ``prometheus.scrape_configs``. Their
targets must match endpoints that the workload actually serves.

See :ref:`ref_paas_config_prometheus` for detailed Prometheus configuration options.
See :ref:`ref_paas_config_structured_logging` for detailed structured logging options.

Relation settings
-----------------

Use ``relations`` to set static values that the charm sends to related applications.
Keys are endpoint names declared under ``requires`` in ``charmcraft.yaml``. These values
are packaged with the charm and cannot be changed with ``juju config``.

Endpoints that use the ``ingress`` or ``oauth`` interface accept settings. Endpoints
that aren't listed use the defaults. The charm rejects unknown keys, endpoints that
aren't declared, and endpoints that use another interface.

Ingress endpoints
~~~~~~~~~~~~~~~~~

Any endpoint declared under ``requires`` with ``interface: ingress`` is managed by the
charm. You can declare multiple ``ingress`` endpoints to expose different ports or
services from the same charm. The ``ingress`` endpoint is the primary ingress used for
``BASE_URL`` and OAuth redirects; additional ingress endpoints do not affect ``BASE_URL``
or OAuth readiness. Every ingress endpoint asks the ingress provider to strip the
matched path prefix before forwarding requests, like the primary ingress.

The following example exposes a separate, password-protected admin application on workload
port ``8001`` through ``admin-ingress``. The primary ``ingress`` endpoint continues to route
to the user application on its application port. The workload must provide the admin listener;
this setting does not start a service.

.. code-block:: yaml

    relations:
      admin-ingress:
        port: 8001

.. note::

    Do not use ingress as a Prometheus scrape target for per-unit metrics. Ingress can route
    consecutive requests to different units, so scraping through it provides an incomplete and
    inconsistent view of those metrics. Use the Prometheus integration and the targets described
    in :ref:`ref_paas_config_prometheus` instead.

.. list-table::
   :header-rows: 1

   * - Key
     - Type
     - Default
     - Description
   * - ``port``
     - Integer
     - Workload application port
     - Workload port that the ingress provider routes this endpoint to (between 1 and
       65535). Only additional ingress endpoints accept it: the primary ``ingress`` endpoint
       always uses the application port, and the charm rejects ``relations.ingress.port``.
       The ingress provider decides the external port and the routing. When the relation is
       established, the charm also opens this TCP port on the unit.

OAuth endpoints
~~~~~~~~~~~~~~~

.. code-block:: yaml

    relations:
      oidc:  # Use your OAuth endpoint name from the requires section of charmcraft.yaml.
        redirect-path: /callback
        scopes: [openid, profile, email]

.. list-table::
   :header-rows: 1

   * - Key
     - Type
     - Default
     - Description
   * - ``redirect-path``
     - String
     - ``/callback``
     - Path component of the redirect URI. The charm appends it to the application
       base URL and registers the result with the OAuth provider.
   * - ``scopes``
     - List of strings
     - ``[openid, profile, email]``
     - Scopes requested from the OAuth provider. Must include ``openid``. Scopes must
       be non-empty and must not contain whitespace.

Once the OAuth client is available, the charm passes the redirect path and space-separated
scopes to the workload as ``<PREFIX>_<ENDPOINT>_REDIRECT_PATH`` and
``<PREFIX>_<ENDPOINT>_SCOPES``. The prefix is ``FLASK`` for Flask, ``DJANGO`` for Django,
and ``APP`` for ExpressJS, FastAPI, and Go. The endpoint name is upper-cased with hyphens
replaced by underscores, for example ``FLASK_OIDC_REDIRECT_PATH``. Without an OAuth client,
these variables are absent.

Spring Boot receives the full redirect URI and comma-separated scopes as
``spring.security.oauth2.client.registration.<endpoint>.redirect-uri`` and ``.scope``
instead of the two environment variables above.

Environment variable name mappings
----------------------------------

Use ``config.options`` to rename environment variables generated from charm configuration
options, including framework-provided options. Mappings refer to existing options; they
do not declare options or set their values.

This example assumes ``log-level`` is a string option and ``credentials`` has ``type: secret``:

.. code-block:: yaml
   :caption: paas-config.yaml

    config:
      options:
        log-level:
          env-var: LOG_LEVEL
        credentials:
          secret-env-vars:
            username: SERVICE_USERNAME
            password: SERVICE_PASSWORD

Each option must use exactly one field: ``env-var`` for a non-secret option, or
``secret-env-vars`` for an option declared with ``type: secret``.

Source names must match options declared in ``charmcraft.yaml`` or ``config.yaml`` exactly.
Framework options with environment outputs, such as ``app-secret-key`` and ``flask-debug``,
can be mapped. Options that only configure files or arguments, such as Gunicorn's
``webserver-workers``, cannot. Settings declared only in ``paas-config.yaml``, such as
``port``, are not charm configuration options and cannot be mapping sources.

Destination names are used exactly as written, without adding prefixes or changing punctuation
or case. They must be non-empty strings without NUL characters or ``=``. Other characters
are accepted, but the workload and any shell scripts must support the chosen names.

Mappings replace default names rather than add aliases. In Flask, the example emits
``LOG_LEVEL`` instead of ``FLASK_LOG_LEVEL``. Unmapped options retain their existing names.
Other sources can still produce a variable with the original name.

Without a mapping, user-defined options cannot replace framework fields with matching names,
even when those fields have no value. For example, a user-defined ``application-root`` option
does not replace Flask's ``flask-application-root`` setting unless it is explicitly mapped.

Secret entries
~~~~~~~~~~~~~~

Keys under ``secret-env-vars`` are exact Juju secret content keys. The example renames
the ``username`` and ``password`` entries of the secret configured through ``credentials``.
Unmapped entries retain their default environment variable names.

For ``app-secret-key``, use ``secret-env-vars: {value: SESSION_SECRET}`` to rename the
application's secret key. The mapping also applies to the automatically generated key
when no secret is configured.

Configured secrets must pass the option's usual validation. ``app-secret-key`` requires
exactly one content entry named ``value``. If the secret passes validation but does not
contain a mapped key, the charm skips that entry and logs a warning. The warning names
the option, missing key, and destination variable, but never includes the secret value.

For framework options exposing a secret as a JSON object, mapped entries are removed from
that object; unmapped entries remain in the original output.

Values and defaults
~~~~~~~~~~~~~~~~~~~

For framework options, mappings use the values already prepared by the framework, with
their existing encoding. For user-defined options, strings pass through unchanged;
booleans and numbers are JSON-encoded (for example, ``false`` becomes the string
``"false"``). Configuration validation and secret resolution still apply.

Defaults are mapped too. A ``log-level`` default of ``info`` emits ``LOG_LEVEL=info``
without the operator setting the option. Resetting an option uses its default rather
than making it unset.

If an option has no value, its mapping adds no environment variable and leaves any existing
destination variable unchanged. Empty strings, ``false``, and zero count as values and
replace existing destination values. Options without mappings keep their existing behavior
when unset.

Precedence and collisions
~~~~~~~~~~~~~~~~~~~~~~~~~

Environment variables are applied in this order, from lowest to highest priority:

.. list-table::
   :header-rows: 1

   * - Priority
     - Source
   * - 1
     - Charm configuration and framework-generated settings.
   * - 2
     - Built-in relations and Prometheus metrics.
   * - 3
     - Custom relations, in registration order.
   * - 4
     - Explicit ``config.options`` mappings whose sources have values.
   * - 5
     - Environment variable templates (``env``) whose referenced values are available
       (or have defaults).

The charm logs a warning when a relation replaces a configuration or framework variable,
or when a mapping replaces an existing variable. Warnings name the destination variable
without logging its value. Mapping warnings also name the source option.

Each mapping reads its own option's value, so two options can swap environment variable names.
Mappings can also replace framework variables. Charm authors must ensure that the workload
still works with the chosen names.

Environment variable templates
------------------------------

Use ``env`` to build workload environment variables from relation data, charm
configuration, and application settings. Each key is an environment variable name, used
exactly as written. Each value is a template:

.. code-block:: yaml

    env:
      DATABASE_URL: "{{ relations.postgresql.connect_string }}"
      MAIL_SERVER: "{{ relations.smtp.host }}:{{ relations.smtp.port }}"
      AUTH_ISSUER: "{{ relations.oidc.issuer_url }}"
      PUBLIC_URL: "{{ app.base_url }}"
      LOG_LEVEL: "{{ config['log-level'] | default('info') }}"
      API_TOKEN: "{{ config.credentials.token }}"
      PRICE_LABEL: costs $5

Template syntax:

* Use Jinja output expressions with static dotted paths or quoted keys, such as
  ``{{ relations['http-proxy'].https_proxy }}``. Quote YAML values that begin with ``{{``.
* ``default('text')`` supplies a literal string if a field or its parent is absent.
  An empty string, zero or false is a value and does not trigger the default.
* Text outside expressions is literal, including dollar signs. Dynamic keys, calls,
  control statements and filters other than the single-string ``default`` are not supported.

The following namespaces are available:

.. list-table::
   :header-rows: 1

   * - Namespace
     - Fields
   * - ``app``
     - ``name`` (Juju application name), ``base_url``, and ``port``.
   * - ``config``
     - Charm configuration options by exact name, for example ``{{ config['log-level'] }}``.
       Reference content keys of ``secret`` options as ``{{ config.credentials.token }}``.
       Booleans render as ``true`` or ``false``.
   * - ``relations``
     - Data of the relation with that endpoint name, as listed below.

Relation fields:

.. list-table::
   :header-rows: 1

   * - Relation
     - Fields
   * - Databases (``postgresql``, ``mysql``, ``mongodb``)
     - ``uris``, ``connect_string``, ``scheme``, ``netloc``, ``path``, ``params``,
       ``query``, ``fragment``, ``username``, ``password``, ``hostname``, ``port``,
       and ``name``.
   * - ``rabbitmq``
     - ``hostname``, ``hostnames`` (JSON array), ``port``, ``username``, ``password``,
       ``vhost``, ``connect_strings`` (comma-separated URLs), and the URL parts listed for
       databases except ``name``.
   * - ``valkey``
     - The relation data fields (such as ``mode``, ``version``, ``read_only_endpoints``
       and ``sentinel_endpoints``, both comma-separated strings), plus the URL parts listed
       for databases.
   * - OAuth endpoints (``<oauth-endpoint-name>``)
     - ``client_id``, ``client_secret``, ``issuer_url``, ``authorization_endpoint``,
       ``token_endpoint``, ``userinfo_endpoint``, ``jwks_endpoint``, ``scopes``
       (space-separated string), ``provider_name``, ``redirect_path``, ``redirect_uri``,
       and ``user_name_attribute``.
   * - ``tracing``
     - ``endpoint`` and ``service_name``.
   * - ``ingress``
     - ``url`` (published ingress URL; absent until ingress is ready).
   * - ``peers``
     - ``fqdns`` (comma-separated FQDNs of remote peer units; absent when no peer units exist).
   * - ``openfga``, ``s3``, ``saml``, ``smtp``, ``http-proxy``
     - The relation data fields, using their Python attribute names, for example
       ``{{ relations.s3.access_key }}``. Collection fields (such as ``s3.tls_ca_chain``,
       ``s3.attributes``, ``saml.certificates``, ``saml.endpoints``, and ``smtp.recipients``)
       render as JSON arrays.

Collection fields (Python lists, tuples, and mappings) render as JSON. Secret values render
in plain text. RabbitMQ and Valkey connection URLs percent-encode credentials; their separate
``username`` and ``password`` fields contain the raw values. Templates containing NUL
characters fail startup validation with ``PaasConfigError``; if a runtime value (such as a
config option or secret) introduces a NUL character, the unit enters ``BlockedStatus``.

Templates are applied after every other source, so they can replace any variable.
When a reference without a default has no value, for example because the relation is
absent, the variable is not set by the template and any existing variable with that name
is kept. The charm logs the unresolved references without logging values. A template only
sets or overrides its own destination variable; the default environment variables generated
for relations and charm configuration remain set (for example, setting ``DATABASE_URL``
.. note::

    Database relations are handled only for endpoints named ``postgresql``, ``mysql`` or
    ``mongodb`` that use the matching ``postgresql_client``, ``mysql_client`` or
    ``mongodb_client`` interface. An endpoint that uses one of these interfaces under another
    name, for example ``main-db``, is not handled: the charm logs a warning and does not set
    its database environment variables or template fields.

does not remove ``POSTGRESQL_DB_CONNECT_STRING``).

When the charm initializes, it validates all templates and fails the hook with
``PaasConfigError`` if any template has invalid syntax, unknown namespaces, unknown ``app``
fields, unknown configuration options, or undeclared relation endpoints.
A ``secret`` option must be referenced with a content key. Built-in relation fields are
validated even when no provider is related: a default handles missing data but does not
hide a misspelled field. Custom relations are not exposed to ``env`` templates.

Validation
----------

The ``paas-config.yaml`` file is validated when the charm initializes to handle a hook.
If validation fails, the hook fails and Juju reports an error. The charm author must
correct the file and repack the charm. Existing applications need the corrected charm
revision; see the `Juju refresh command
<https://documentation.ubuntu.com/juju/3.6/reference/juju-cli/list-of-juju-cli-commands/refresh/>`_
for updating a deployed application.

Common validation errors include:

* Invalid YAML syntax
* Unknown fields
* Missing required fields in nested configuration sections
* Invalid field values
* Unknown source options or mapping fields that do not match an option's declared type
* Duplicate mapping destinations, even when a source is unset
* Ambiguous source option names such as ``foo-bar`` and ``foo_bar``, which the library
  treats identically

Functionality provided
----------------------

The file ``paas-config.yaml`` allows you to:

* Configure the application server port
* Configure the workload metrics endpoint
* Define custom Prometheus scrape targets for metrics collection
* Enable structured framework logs in JSON format
* Rename environment variables generated from config options and secrets
* Build environment variables from relation data with ``env`` templates

For the detailed configuration schema and detailed examples, see:

.. toctree::
   :maxdepth: 1

   Prometheus configuration <paas-config-prometheus>
   Structured logging configuration <paas-config-structured-logging>
