.. _ref_juju_events:

Juju events
===========

For a web app charm, the following events are observed:

.. list-table::
  :header-rows: 1
  :widths: 1 1 1

  * - Hook
    - Description
    - Action
  * - :ref:`\<container name\>_pebble_ready <juju:hook-container-pebble-ready>`
    - Fired on Kubernetes charms when the requested container is ready.
    - Validate the charm configuration, run pending migrations and restart the workload.
  * - ``config_changed``
    - Usually fired in response to a configuration change using the CLI.
    - Validate the charm configuration, run pending migrations and restart the workload.
  * - ``leader_elected``
    - Fired when a new leader unit is elected.
    - Validate the charm configuration and relations, initialize the application secret key if
      needed, and restart the workload without explicitly re-running migrations.
  * - ``peers_relation_created``
    - Fired when the peer relation is first created.
    - Validate the charm configuration, run pending migrations and restart the workload.
  * - ``peers_relation_changed``
    - Fired when a new unit joins in an existing relation and whenever the related unit changes its settings.
    - Validate the charm configuration, run pending migrations and restart the workload.
  * - ``peers_relation_departed``
    - Fired when a unit departs from an existing relation.
    - Validate the charm configuration, run pending migrations and restart the workload.
  * - ``update_status``
    - Fired at regular intervals.
    - Restart the workload if the last database migration failed, and refresh the ingress
      relation data.
  * - ``secret_changed``
    - Fired when the secret owner publishes a new secret revision.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``database_created``
    - Fired when a new database is created.
    - Validate the configuration, re-run migrations and restart the workload.
  * - ``endpoints_changed``
    - Fired when the database endpoints change.
    - Validate the configuration, re-run migrations and restart the workload.
  * - ``<database relation name>_relation_broken``
    - Fired when a database relation is removed.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``ingress_ready``
    - Fired when the ingress for the web app is ready.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``ingress_revoked``
    - Fired when the ingress for the web app is not ready anymore.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``valkey_resource_created``
    - Fired when the Valkey relation data is available.
    - Validate the configuration, re-run migrations and restart the workload.
  * - `s3_credentials_changed <https://github.com/canonical/data-platform-libs>`_
    - Fired when the S3 credentials are changed.
    - Validate the configuration, re-run migrations and restart the workload.
  * - `s3_credentials_gone <https://github.com/canonical/data-platform-libs>`_
    - Fired when the S3 credentials are removed.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``saml_data_available``
    - Fired when new SAML data is present in the relation.
    - Validate the configuration, re-run migrations and restart the workload.
  * - ``saml_relation_broken``
    - Fired when the SAML relation is removed.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``rabbitmq_ready``
    - Emitted by the RabbitMQ requirer on relation changed or departed, when relation data is available.
    - Validate the configuration, re-run migrations and restart the workload.
  * - ``rabbitmq_connected``
    - Emitted by the RabbitMQ requirer when the relation is joined.
    - Validate the configuration, re-run migrations and restart the workload.
  * - ``rabbitmq_joined``
    - Fired when a new unit joins in an existing relation.
    - Emit a connected event and request access to the RabbitMQ server.
  * - ``rabbitmq_changed``
    - Fired when a new unit joins in an existing relation and whenever the related unit changes its settings.
    - Emit a ready event if the RabbitMQ relation data is available.
  * - ``rabbitmq_broken``
    - Fired when the RabbitMQ relation is removed.
    - Emit a departed event.
  * - ``rabbitmq_departed``
    - Emitted by the RabbitMQ requirer when the relation is broken.
    - Validate the charm configuration, run pending migrations and restart the workload.
  * - ``tracing_endpoint_changed``
    - Fired when one of the receiver endpoints changes.
    - Validate the charm configuration, run pending migrations and restart the workload.
  * - ``tracing_endpoint_removed``
    - Fired when one of the receiver endpoints is removed.
    - Validate the charm configuration, run pending migrations and restart the workload.
  * - ``smtp_data_available``
    - Fired when new SMTP data is present in the relation.
    - Validate the charm configuration, run pending migrations and restart the workload.
  * - ``oauth_info_changed``
    - Fired when the OAuth provider information changes.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``oauth_info_removed``
    - Fired when the OAuth provider information is removed.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``http_proxy_relation_changed``
    - Fired when a new unit joins in an existing relation and whenever the related unit changes its settings.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``openfga_store_created``
    - Fired when the OpenFGA store is created.
    - Validate the configuration, run pending migrations and restart the workload.
  * - ``create_superuser_action``
    - Fired when the ``create-superuser`` action is run. Django charms only.
    - Create a Django superuser in the workload container. The workload isn't restarted.
  * - ``rotate_secret_key_action``
    - Fired when the ``rotate-secret-key`` action is run. The action fails on non-leader units.
    - Generate a new secret token for the application and restart the workload. The action
      also fails if the charm is still initializing.

.. seealso::

    :ref:`Hook | Juju documentation <juju:hook>`

.. _ref_restart_events:

Restart events
==============

The charm emits two of its own events each time it restarts the workload. Use them to run
work in the container around the restart, for example to write a file that the application
reads at startup or to set up data in the application after its migrations.

.. list-table::
  :header-rows: 1
  :widths: 1 2

  * - Event
    - When it is emitted
  * - ``pre_restart``
    - After the Pebble layer is written and before the database migrations run. Files written
      here exist when the migrations and the application start.
  * - ``post_restart``
    - After the plan is applied and the workload service has been restarted. If the migrations
      failed, this event is not emitted.

Neither event is emitted when the charm cannot restart the workload, for example because the
workload container is not ready or a required relation is missing.

``post_restart`` does not mean that the application is ready to answer requests. An observer
that calls the application must wait for it or try again later.

Observe the events on the charm, from the charm itself or from a custom relation:

.. code-block:: python
   :caption: src/charm.py

   import paas_charm.flask
   from paas_charm.charm import RestartEvent


   class MyCharm(paas_charm.flask.Charm):
       def __init__(self, *args, **kwargs):
           super().__init__(*args, **kwargs)
           self.framework.observe(self.on.pre_restart, self._write_config_file)

       def _write_config_file(self, event: RestartEvent) -> None:
           config = self._render_config()
           self._container.push("/app/config.yaml", config, make_dirs=True)

.. code-block:: python
   :caption: src/charm.py, from a custom relation

   import ops
   import paas_charm.flask
   from paas_charm.charm import RestartEvent
   from paas_charm.relations import CustomRelation, OnChange


   class MyRelation(CustomRelation):
       relation_name = "my-relation"

       def setup(self, on_change: OnChange) -> None:
           self.charm.framework.observe(self.charm.on.pre_restart, self._write_certificate)

       def _write_certificate(self, event: RestartEvent) -> None:
           container = self.charm.unit.get_container(self.context.container_name)
           ...

The events carry no data. Observers read what they need from the charm.

A relation should use ``self.context`` and ``self.charm``: ``context.container_name`` names
the workload container, and ``self.charm.unit.get_container(context.container_name)`` returns
it.

A charm reads the attributes the framework already uses: ``self._container`` is the workload
container, ``self._workload_config`` holds the port, the application directory and the user,
``self._gen_environment()`` returns the environment variables, and
``self._database_migration.get_status()`` tells whether the migrations are pending, completed
or failed. These are internal to paas-charm, so their names may change between releases.

The events run on every unit. An observer that must run on the leader only checks
``charm.unit.is_leader()`` itself.

Status and errors
-----------------

The framework sets the unit to active after the restart unless an observer of the events sets
the unit status to something else. Use a waiting or blocked status to report that the workload
is not ready after the restart.

To stop a restart, an observer raises an error. paas-charm provides these base classes.
Define a subclass for each error of your charm and raise it.

* ``RelationError`` is for a problem with a relation. It needs the name of the relation, as an
  argument or as a class attribute. The unit is blocked with ``<relation>: <message>``.
* ``RestartBlockedError`` is for any other problem that an operator or time must solve. The
  unit is blocked with the message.
* ``RestartFailedError`` fails the hook, so Juju puts the unit in error state and retries the
  hook. Nothing of the failed hook is kept, and the retried hook runs the restart from the
  beginning.

``RestartBlockedError`` and ``RestartFailedError`` share the base class ``RestartHookError``,
which is not raised directly. All classes are in ``paas_charm.exceptions`` and are also
exported by ``paas_charm.relations``.

When an observer raises ``RelationError`` or ``RestartBlockedError``:

* the restart stops: if the error is raised in ``pre_restart``, the migrations do not run and
  the workload is not restarted;
* the unit is set to the status of the error, blocked by default;
* the restart is tried again at the next ``update-status`` event, and also on any other event
  that restarts the workload.

A subclass that expects the problem to clear by itself can report waiting instead of blocked:

.. code-block:: python

   import ops
   from paas_charm.exceptions import RelationError, RestartBlockedError, RestartFailedError


   class CertificateNotIssuedError(RelationError):
       relation = "certificates"
       status_class = ops.WaitingStatus


   class GroupSyncError(RestartBlockedError):
       """Raised when the editorial groups cannot be synchronised."""


   class BootstrapFailedError(RestartFailedError):
       """Raised when the application bootstrap must be retried by Juju."""

``status_class`` can be ``ops.BlockedStatus`` or ``ops.WaitingStatus``. Any other status is
replaced with blocked.

``RelationDataError`` is a subclass of ``RelationError``, so raised from an observer it
behaves like any ``RelationError``. ``CharmConfigInvalidError`` raised from an observer blocks
the unit but the restart is not tried again at ``update-status``; use ``RestartBlockedError``
instead.

Any other exception fails the hook, like ``RestartFailedError``.

When a restart stops, the observers after the one that raised do not run for that restart.
They run at the next restart. Observers must be safe to run again, because the workload
restarts on most reconciliations.

The events cannot be deferred. A deferred observer would run again at the start of a later
hook, outside of any restart.

If the charm replaces the App of the framework with a subclass that overrides ``restart()``,
the override has to call ``super().restart()``. paas-charm sets the two callbacks on the App
instance before it calls ``restart()``, so the events are emitted from ``super().restart()``.
The signature of ``App.restart()`` does not change.

If a charm replaces the ``on`` attribute of the charm class with the events class of a charm
library, it keeps that class. paas-charm adds ``pre_restart`` and ``post_restart`` to it when
the charm starts, so the charm has both the events of the library and the restart events. The
charm does not need to change its events class.

.. seealso::

    :ref:`Custom relations API <ref_custom_relations>`
