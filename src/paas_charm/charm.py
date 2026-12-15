# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""The base charm class for all application charms."""

import abc
import logging
import pathlib
import typing

import ops
from charms.data_platform_libs.v0.data_interfaces import DatabaseRequiresEvent
from charms.traefik_k8s.v2.ingress import IngressPerAppRequirer
from ops import RelationMeta
from ops.model import Container
from pydantic import BaseModel, ValidationError

from paas_charm.app import App, WorkloadConfig
from paas_charm.charm_state import (
    CharmState,
    IntegrationRequirers,
    framework_config_option_fields,
    is_user_defined_config,
)
from paas_charm.charm_utils import block_if_invalid_data
from paas_charm.database_migration import DatabaseMigration, DatabaseMigrationStatus
from paas_charm.databases import make_database_requirers
from paas_charm.env_templates import validate_env_templates
from paas_charm.exceptions import (
    CharmConfigInvalidError,
    CustomRelationError,
    RelationDataError,
    RelationError,
    RestartBlockedError,
    RestartFailedError,
)
from paas_charm.http_proxy import HttpProxyRelation
from paas_charm.oauth import PaaSOAuthRequirer
from paas_charm.observability import Observability
from paas_charm.openfga import OpenfgaRelation
from paas_charm.opensearch import OpenSearchRelation
from paas_charm.paas_config import (
    FRAMEWORKS_SUPPORTING_LOGGING_FORMAT,
    PRIMARY_INGRESS_ENDPOINT,
    ConfigOptions,
    IngressRelationConfig,
    LoggingFormat,
    OAuthRelationConfig,
    read_paas_config,
)
from paas_charm.peers import Peers
from paas_charm.rabbitmq import RabbitMQRelation
from paas_charm.relations import Context, CustomRelation
from paas_charm.s3 import S3Relation
from paas_charm.saml import SamlRelation
from paas_charm.secret_key import SecretKeyStorage
from paas_charm.smtp import SmtpRelation
from paas_charm.template_context import template_endpoints
from paas_charm.tracing import TracingRelation
from paas_charm.utils import (
    build_validation_error_message,
    config_get_with_secret,
    config_metadata,
    get_endpoints_by_interface_name,
    merge_cos_directories,
)
from paas_charm.valkey import ValkeyRelation

logger = logging.getLogger(__name__)


class RestartEvent(ops.EventBase):
    """Event emitted by the charm while it restarts the workload.

    The charm emits ``pre_restart`` after the Pebble layer is written and before the
    database migrations run. It emits ``post_restart`` after the plan is applied and
    the workload service has been restarted. Neither event is emitted when the charm
    is not ready to restart the workload.

    The event carries no data. Observers read what they need from the charm that emits
    the event: its workload container, workload configuration, environment variables and
    database migration status keep the names they have in the charm.

    ``post_restart`` does not mean that the application is ready to answer requests.
    An observer that calls the application must be ready to wait for it or to try again.
    """

    def defer(self) -> None:
        """Refuse to defer the event.

        A deferred observer would run again at the start of a later hook, outside of any
        restart. To stop the restart, raise an exception instead.

        Raises:
            RuntimeError: always.
        """
        raise RuntimeError(
            "restart events cannot be deferred; raise an exception to stop the restart"
        )


class _RestartStoppedError(Exception):
    """An observer of the restart events stopped the restart.

    Attrs:
        error: the error raised by the observer.
    """

    def __init__(self, error: RelationError | RestartBlockedError):
        """Initialize the error.

        Args:
            error: the error raised by the observer.
        """
        super().__init__(str(error))
        self.error = error


class PaasCharm(abc.ABC, ops.CharmBase):  # pylint: disable=too-many-instance-attributes
    """PaasCharm base charm service mixin.

    Attrs:
        framework_config_class: base class for the framework config.
        paas_config_framework_fields: Mapping from framework fields to paas-config fields.
        custom_relations: Classes describing charm relations.
        builtin_relations: Built-in relation classes, overridable by framework charms.
    """

    framework_config_class: type[BaseModel]
    paas_config_framework_fields: dict[str, str] = {}
    custom_relations: list[type[CustomRelation]] = []
    builtin_relations: list[type[CustomRelation]] = [
        ValkeyRelation,
        S3Relation,
        SamlRelation,
        SmtpRelation,
        OpenSearchRelation,
        OpenfgaRelation,
        TracingRelation,
        RabbitMQRelation,
        HttpProxyRelation,
    ]
    # Unit-local state kept between hooks. ``stopped`` records that an observer of the
    # restart events stopped the last restart, so that update-status tries it again.
    _restart_state = ops.StoredState()

    @property
    @abc.abstractmethod
    def _workload_config(self) -> WorkloadConfig:
        """Return an WorkloadConfig instance."""

    @abc.abstractmethod
    def _create_app(self) -> App:
        """Create an App instance."""

    @property
    def _state_dir(self) -> pathlib.Path:
        """Directory used for storing application related state. Ex: db migration state."""
        # It is  fine to use the tmp directory here as it is only used for storing the state
        # of the application. State only supposed to live within the lifecycle of the container.
        return pathlib.Path("/tmp/paas-charm")  # nosec: B108

    def _define_restart_events(self) -> None:
        """Define the restart events on the ``on`` object of the charm.

        The events are defined on the class of ``on``, the same way ``ops`` adds the
        relation events. A charm that replaces ``on`` with the events class of a charm
        library therefore keeps its own events and also has the restart events.
        """
        events_class = type(self.on)
        for kind in ("pre_restart", "post_restart"):
            if not hasattr(events_class, kind):
                self.on.define_event(kind, RestartEvent)

    def __init__(self, framework: ops.Framework, framework_name: str) -> None:
        """Initialize the instance.

        Args:
            framework: operator framework.
            framework_name: framework name.

        Raises:
            CharmConfigInvalidError: if ``framework_logging_format`` is set for an unsupported
                framework.
        """
        super().__init__(framework)
        self._restart_state.set_default(stopped=False)
        self._define_restart_events()
        self._framework_name = framework_name
        requires: dict[str, RelationMeta] = self.framework.meta.requires
        relation_interfaces = {
            endpoint: meta.interface_name for endpoint, meta in requires.items()
        }
        self._paas_config = read_paas_config(relation_interfaces)
        config_options: ConfigOptions = self._paas_config.config
        if config_options.options:  # pylint: disable=no-member
            options = config_metadata(pathlib.Path(self.charm_dir))["options"]
            framework_fields = framework_config_option_fields(
                self.framework_config_class, options.keys()
            )
            unsupported = {
                option
                for option in options
                if not is_user_defined_config(option, framework_name)
                and option not in framework_fields
            }
            config_options.validate_sources(options, unsupported)  # pylint: disable=no-member

        self._secret_key = SecretKeyStorage(charm=self, label="app-secret-key")
        self._peers = Peers(charm=self)
        self._database_requirers = make_database_requirers(self, self.app.name)

        self._database_migration = DatabaseMigration(
            container=self.unit.get_container(self._workload_config.container_name),
            state_dir=self._state_dir,
        )

        self._ingresses = self._init_ingresses(requires)
        self._ingress: IngressPerAppRequirer = self._ingresses[PRIMARY_INGRESS_ENDPOINT][0]
        self._oauth = self._init_oauth(requires)

        if self._paas_config.framework_logging_format != LoggingFormat.NONE:
            supported = FRAMEWORKS_SUPPORTING_LOGGING_FORMAT.get(
                self._paas_config.framework_logging_format, set()
            )
            if self._framework_name not in supported:
                raise CharmConfigInvalidError(
                    f"framework_logging_format '{self._paas_config.framework_logging_format}' "
                    f"is not supported for the '{self._framework_name}' framework. "
                    f"Supported frameworks: {sorted(supported) or 'none'}."
                )
        self._observability = Observability(
            charm=self,
            container_name=self._workload_config.container_name,
            cos_dir=self.build_cos_dir(),
            metrics_port=self._workload_config.metrics_port,
            metrics_path=self._workload_config.metrics_path or "/metrics",
            prometheus_config=self._paas_config.prometheus,
        )

        self.framework.observe(self.on.config_changed, self._reconcile_without_migrations)
        self.framework.observe(self.on.leader_elected, self._reconcile_without_migrations)
        self.framework.observe(self.on.rotate_secret_key_action, self._on_rotate_secret_key_action)
        self.framework.observe(
            self.on.peers_relation_created,
            self._reconcile_without_migrations,
        )
        self.framework.observe(
            self.on.peers_relation_changed,
            self._reconcile_without_migrations,
        )
        self.framework.observe(
            self.on.peers_relation_departed,
            self._reconcile_without_migrations,
        )
        self.framework.observe(self.on.update_status, self._on_update_status)
        self.framework.observe(self.on.secret_changed, self._reconcile_without_migrations)
        for database_requirer in self._database_requirers.values():
            self.framework.observe(
                database_requirer.on.database_created,
                self._reconcile_with_migrations,
            )
            self.framework.observe(
                database_requirer.on.endpoints_changed,
                self._reconcile_with_migrations,
            )
            self.framework.observe(
                self.on[database_requirer.relation_name].relation_broken,
                self._reconcile_without_migrations,
            )
        self.framework.observe(
            self.on[self._workload_config.container_name].pebble_ready,
            self._reconcile_without_migrations,
        )

        self._custom_relations: list[CustomRelation] = self._init_custom_relations(
            builtin_relations=self.builtin_relations
        )
        self._template_relations: list[CustomRelation] = self._active_builtin_template_relations()
        if self._paas_config.env:
            validate_env_templates(
                self._paas_config.env,
                endpoints=template_endpoints(
                    requires=requires,
                    peers=self.framework.meta.peers,
                    has_oauth=self._oauth is not None,
                    database_endpoints=self._database_requirers,
                    builtin_relations=self._template_relations,
                ),
                config_options=config_metadata(pathlib.Path(self.charm_dir)).get("options", {}),
            )

    def _active_builtin_template_relations(self) -> list[CustomRelation]:
        """Return active built-in wrapper relations eligible for ``env`` templates.

        Returns:
            Built-in wrapper relation instances eligible for ``env`` templates.
        """
        return [
            relation
            for relation in self._custom_relations
            if type(relation) in self.builtin_relations
        ]

    def _init_ingresses(
        self, requires: dict[str, RelationMeta]
    ) -> dict[str, tuple[IngressPerAppRequirer, int]]:
        """Initialize all declared ingress relations.

        Args:
            requires: relation requires dictionary from metadata

        Returns:
            Mapping of each declared ingress endpoint name to its
            ``(IngressPerAppRequirer, port)`` tuple.
        """
        ingresses: dict[str, tuple[IngressPerAppRequirer, int]] = {}
        for endpoint_name, _ in get_endpoints_by_interface_name(requires, "ingress"):
            ingress_config = (
                self._paas_config.get_relation_config(endpoint_name, IngressRelationConfig)
                or IngressRelationConfig()
            )
            port = (
                ingress_config.port
                if endpoint_name != PRIMARY_INGRESS_ENDPOINT and ingress_config.port is not None
                else self._workload_config.port
            )
            requirer = IngressPerAppRequirer(
                self,
                relation_name=endpoint_name,
                port=port,
                strip_prefix=True,
            )
            self.framework.observe(requirer.on.ready, self._reconcile_without_migrations)
            self.framework.observe(requirer.on.revoked, self._reconcile_without_migrations)
            ingresses[endpoint_name] = (requirer, port)
        return ingresses

    def _init_oauth(self, requires: dict[str, RelationMeta]) -> "PaaSOAuthRequirer | None":
        """Initialize the OAuth relation if its required.

        Args:
            requires: relation requires dictionary from metadata

        Returns:
            Returns the OAuth relation or None
        """
        _oauth = None
        oauth_integrations = get_endpoints_by_interface_name(requires, "oauth")
        if len(oauth_integrations) != 1:
            return None
        endpoint_name = oauth_integrations[0][0]
        oauth_config = (
            self._paas_config.get_relation_config(endpoint_name, OAuthRelationConfig)
            or OAuthRelationConfig()
        )
        _oauth = PaaSOAuthRequirer(
            charm=self,
            base_url=self._base_url,
            relation_name=endpoint_name,
            charm_config=self.config,
            oauth_config=oauth_config,
        )
        self.framework.observe(_oauth.on.oauth_info_changed, self._reconcile_without_migrations)
        self.framework.observe(_oauth.on.oauth_info_removed, self._reconcile_without_migrations)
        return _oauth

    def _build_custom_relation_context(self) -> Context:
        """Build the read-only :class:`Context` injected into custom relations.

        Returns:
            A :class:`Context` populated with the current charm configuration.
        """
        return Context(
            app_name=self.app.name,
            framework_name=self._framework_name,
            port=self._workload_config.port,
            container_name=self._workload_config.container_name,
            config=self._resolve_charm_config(),
        )

    def _init_custom_relations(
        self, builtin_relations: list[type[CustomRelation]] | None = None
    ) -> list[CustomRelation]:
        """Instantiate and wire author-supplied custom relations.

        Each class in :attr:`custom_relations` is validated against the charm
        metadata, instantiated as an ``ops.Object`` child, injected with
        :class:`Context` and the required flag (read from the metadata
        ``optional`` field), and finally set up with the reconcile callback.

        Builtin relation classes are only required if declared and
        non-optional in the metadata.

        Returns:
            The list of instantiated custom relations.
        """
        builtin_relations = builtin_relations or []
        # Built-in relations come first so that custom relations, merged later, take precedence.
        relations_list = builtin_relations + (self.custom_relations or [])
        if not relations_list:
            return []
        builtin_set = set(builtin_relations)
        context = self._build_custom_relation_context()
        requires: dict[str, RelationMeta] = self.framework.meta.requires
        relations: list[CustomRelation] = []
        for relation_class in relations_list:
            if not isinstance(relation_class, type) or not issubclass(
                relation_class, CustomRelation
            ):
                raise CustomRelationError(f"non-CustomRelation entry: {relation_class!r}")
            relation_name = relation_class.relation_name
            if relation_name not in requires:
                if relation_class not in builtin_set:
                    raise CustomRelationError(f"Unused custom relation: {relation_class!r}")
                continue
            instance = relation_class(self)
            # Framework-injected private state; pylint: disable=protected-access
            instance._context = context
            instance._required = not requires[relation_name].optional
            instance.setup(on_change=self._reconcile)
            relations.append(instance)
        return relations

    def get_framework_config(self) -> BaseModel:
        """Return the framework related configurations.

        Raises:
            CharmConfigInvalidError: if charm config is not valid.

        Returns:
             Framework related configurations.
        """
        # Will raise an AttributeError if it the attribute framework_config_class does not exist.
        framework_config_class = self.framework_config_class
        config = self._resolve_charm_config()
        for framework_field, paas_config_field in self.paas_config_framework_fields.items():
            model_field = framework_config_class.model_fields[framework_field]
            key = model_field.alias or framework_field
            # These values are only configurable through paas-config.yaml.
            config.pop(key, None)
            if paas_config_field in self._paas_config.model_fields_set:
                config[key] = getattr(self._paas_config, paas_config_field)

        try:
            return framework_config_class.model_validate(config)
        except ValidationError as exc:
            error_messages = build_validation_error_message(exc)
            logger.error(error_messages.long)
            raise CharmConfigInvalidError(error_messages.short) from exc

    def build_cos_dir(self) -> pathlib.Path:
        """Build and return a merged directory with COS files.

        Returns:
            Return the merged directory with COS related files.
        """
        default_cos_dir = self.get_cos_default_dir()
        custom_cos_dir = self.get_cos_custom_dir()
        merged_cos_dir = self.get_cos_merged_dir()

        if merged_cos_dir.is_dir():
            return merged_cos_dir

        merge_cos_directories(default_cos_dir, custom_cos_dir, merged_cos_dir)
        return merged_cos_dir

    def get_cos_merged_dir(self) -> pathlib.Path:
        """Return the persistent merged directory with COS related files.

        Returns:
            Return the persistent merged directory with merged COS related files.
        """
        return (self.charm_dir / "cos_merged").absolute()

    def get_cos_default_dir(self) -> pathlib.Path:
        """Return the default directory with COS related files.

        Returns:
            Return the default directory with COS related files.
        """
        return (pathlib.Path(__file__).parent / self._framework_name / "cos").absolute()

    def get_cos_custom_dir(self) -> pathlib.Path:
        """Return the custom directory with COS related files.

        Returns:
            Return the custom directory with COS related files.
        """
        return (self.charm_dir / "cos_custom").absolute()

    @property
    def _container(self) -> Container:
        """Return the workload container."""
        return self.unit.get_container(self._workload_config.container_name)

    @block_if_invalid_data
    def _on_rotate_secret_key_action(self, event: ops.ActionEvent) -> None:
        """Handle the rotate-secret-key action.

        Args:
            event: the action event that trigger this callback.
        """
        if not self.unit.is_leader():
            event.fail("only leader unit can rotate secret key")
            return
        if not self._secret_key.is_ready:
            event.fail("charm is still initializing")
            return
        self._secret_key.rotate()
        event.set_results({"status": "success"})
        self._reconcile()

    def update_app_and_unit_status(self, status: ops.StatusBase) -> None:
        """Update the application and unit status.

        Args:
            status: the desired application and unit status.
        """
        self.unit.status = status
        if self.unit.is_leader():
            self.app.status = status

    # pylint: disable=too-many-return-statements
    def is_ready(self) -> bool:
        """Check if the charm is ready to start the workload application.

        Returns:
            True if the charm is ready to start the workload application.
        """
        self._secret_key.initialize()
        charm_state = self._create_charm_state()
        if not self._container.can_connect():
            logger.info(
                "pebble client in the %s container is not ready",
                self._workload_config.framework,
            )
            self.update_app_and_unit_status(ops.WaitingStatus("Waiting for pebble ready"))
            return False
        if not charm_state.is_secret_key_ready:
            logger.info("application secret key is not initialized")
            self.update_app_and_unit_status(ops.WaitingStatus("Waiting for secret key creation"))
            return False

        if self._has_missing_relations(charm_state):
            return False

        if self._oauth and self._oauth.is_related():
            if not self._oauth.is_client_created():
                logger.warning(msg := f"Please check {self._oauth.get_related_app_name()} charm!")
                self.update_app_and_unit_status(ops.BlockedStatus(msg))
                return False

            if not self._ingress.is_ready():
                logger.warning(msg := "Ingress relation is required for OIDC to work correctly!")
                self.update_app_and_unit_status(ops.BlockedStatus(msg))
                return False

        oauth_integrations = get_endpoints_by_interface_name(self.framework.meta.requires, "oauth")
        if len(oauth_integrations) > 1:
            logger.error(msg := "Multiple OAuth relations are not supported at the moment")
            self.update_app_and_unit_status(ops.BlockedStatus(msg))
            return False
        return True

    def _stop_all_and_set_blocked(self, message: str) -> None:
        """Stop services, mark database migrations as pending and set ``BlockedStatus``."""
        self._create_app().stop_all_services()
        self._database_migration.set_status_to_pending()
        self.update_app_and_unit_status(ops.BlockedStatus(message))

    def _has_missing_relations(self, charm_state: CharmState) -> bool:
        """Check if any relations are missing or not ready."""
        missing_integrations = list(self._missing_required_integrations(charm_state))

        relation_data_error: RelationDataError | None = None
        try:
            missing_integrations.extend(self._missing_custom_relations())
        except RelationDataError as e:
            relation_data_error = e

        if missing_integrations:
            logger.info(message := f"missing integrations: {', '.join(missing_integrations)}")
            self._stop_all_and_set_blocked(message)
            return True

        if relation_data_error:
            logger.error(message := f"RelationDataError: {relation_data_error}")
            self._stop_all_and_set_blocked(message)
            return True

        return False

    def _missing_required_database_integrations(
        self, requires: dict[str, RelationMeta], charm_state: CharmState
    ) -> typing.Generator:
        """Return required database integrations.

        Args:
            requires: relation requires dictionary from metadata
            charm_state: current charm state
        """
        for name in self._database_requirers.keys():
            if (
                name not in charm_state.integrations.databases_relation_data
                or charm_state.integrations.databases_relation_data[name] is None
            ):
                if not requires[name].optional:
                    yield name

    def _missing_required_other_integrations(
        self, requires: dict[str, RelationMeta], charm_state: CharmState
    ) -> typing.Generator:
        """Return required various integrations.

        Args:
            requires: relation requires dictionary from metadata
            charm_state: current charm state
        """
        if self._oauth and not charm_state.integrations.oauth:
            oauth_endpoint_name = get_endpoints_by_interface_name(requires, "oauth")[0][0]
            if not requires[oauth_endpoint_name].optional:
                yield "oauth"

    def _missing_custom_relations(self) -> typing.Generator:
        """Return custom relations that are not established and required.

        For not established but required relations this method returns a list
        of the relation names. If a relation is not ready due to some problems
        with missing / invalid data and raises an exception, the exception
        is propagated to the caller.

        Raises:
            RelationDataError: if relation is not ready due to missing or
            invalid data.
        """  # noqa: DCO051
        for relation in self._custom_relations:
            name = relation.relation_name
            related = any(
                model_relation.active for model_relation in self.model.relations.get(name, [])
            )
            if related:
                # may raise RelationDataError or InvalidRelationDataError
                relation.ensure_ready()
            elif relation.required:
                yield name

    def _missing_required_integrations(
        self, charm_state: CharmState
    ) -> typing.Generator:  # noqa: C901
        """Get list of missing integrations that are required.

        Args:
            charm_state: the charm state
        """
        requires = self.framework.meta.requires
        yield from self._missing_required_database_integrations(requires, charm_state)
        yield from self._missing_required_other_integrations(requires, charm_state)

    def _sync_ingress_ports(self) -> None:
        """Publish ingress requirements and open only the ports of active ingress relations."""
        ports = {self._workload_config.port}
        for ingress, port in self._ingresses.values():
            ingress.provide_ingress_requirements(port=port)
            if any(rel.active for rel in ingress.relations):
                ports.add(port)
        self.unit.set_ports(*(ops.Port(protocol="tcp", port=port) for port in sorted(ports)))

    def _reconcile(self, rerun_migrations: bool = False) -> None:
        """Restart or start the service if not started with the latest configuration.

        Args:
            rerun_migrations: whether it is necessary to run the migrations again.

        Raises:
            RestartFailedError: an observer of the restart events asked to fail the hook.
        """
        try:
            self._sync_ingress_ports()
            if not self.is_ready():
                return

            if rerun_migrations:
                self._database_migration.set_status_to_pending()

            if self._oauth:
                self._oauth.update_client()
            restarting = ops.MaintenanceStatus("Preparing service for restart")
            self.update_app_and_unit_status(restarting)
            app = self._create_app()
            app.set_restart_hooks(
                pre_restart=lambda: self._emit_restart_event(self.on.pre_restart),
                post_restart=lambda: self._emit_restart_event(self.on.post_restart),
            )
            app.restart()
        except _RestartStoppedError as exc:
            self._drop_unfinished_restart_events()
            self._stop_restart(exc.error)
            return
        except CharmConfigInvalidError as exc:
            self._drop_unfinished_restart_events()
            logger.exception("Wrong Charm Configuration")
            self.update_app_and_unit_status(ops.BlockedStatus(exc.msg))
            return
        except RelationDataError as exc:
            self._drop_unfinished_restart_events()
            logger.exception(
                "%s relation data is either invalid, missing or unusable.", exc.relation
            )
            self.update_app_and_unit_status(ops.BlockedStatus(str(exc)))
            return
        except RestartFailedError:
            logger.exception("The restart of the workload failed")
            raise

        self._restart_state.stopped = False
        self._set_active_unless_observers_set_status(restarting)

    def _emit_restart_event(self, bound_event: ops.BoundEvent) -> None:
        """Emit a restart event and mark the errors raised by its observers.

        A ``RelationError``, including ``RelationDataError``, or a ``RestartBlockedError``
        raised by an observer is wrapped, so that ``_reconcile`` can tell it apart from the
        same error raised by the readiness checks or by ``gen_environment()``.

        Args:
            bound_event: the event to emit.

        Raises:
            _RestartStoppedError: an observer stopped the restart.
        """
        try:
            bound_event.emit()
        except (RelationError, RestartBlockedError) as exc:
            raise _RestartStoppedError(exc) from exc

    def _drop_unfinished_restart_events(self) -> None:
        """Drop the restart events whose observers did not finish.

        When an observer raises, ops keeps a notice for it and for the observers that did not
        run yet. The framework catches the error, so the hook succeeds and ops commits the
        notices. Without this, ops would run those observers again at the start of the next
        hook, outside of any restart, and an error raised there would fail that hook.
        """
        # ops has no public API to list or drop notices.
        storage = self.framework._storage  # pylint: disable=protected-access
        dropped: set[str] = set()
        for event_path, observer_path, method_name in list(storage.notices()):
            if ops.Handle.from_path(event_path).kind in ("pre_restart", "post_restart"):
                storage.drop_notice(event_path, observer_path, method_name)
                dropped.add(event_path)
        for event_path in dropped:
            self.framework.drop_snapshot(ops.Handle.from_path(event_path))

    def _stop_restart(self, exc: RelationError | RestartBlockedError) -> None:
        """Report an error raised by an observer of the restart events.

        The unit status is set to the ``status_class`` of the error. The restart is tried
        again at the next ``update-status`` event.

        Args:
            exc: the error raised by the observer.
        """
        logger.exception("The restart of the workload was stopped: %s", exc)
        message = f"{exc.relation}: {exc}" if isinstance(exc, RelationError) else str(exc)
        status_class = exc.status_class
        if not issubclass(status_class, (ops.BlockedStatus, ops.WaitingStatus)):
            logger.warning(
                "%s.status_class must be BlockedStatus or WaitingStatus, using BlockedStatus",
                type(exc).__name__,
            )
            status_class = ops.BlockedStatus
        self.update_app_and_unit_status(status_class(message))
        self._restart_state.stopped = True

    def _set_active_unless_observers_set_status(self, restarting: ops.StatusBase) -> None:
        """Set the unit and the application to active unless an observer set their status.

        Observers of the restart events may set a status to report that the workload is
        waiting or blocked. Such a status is kept.

        Args:
            restarting: the maintenance status that was set before the restart.
        """
        if self.unit.status != restarting:
            # An observer set the unit status.
            return
        self.unit.status = ops.ActiveStatus()
        # Only the leader unit is allowed to read the application status.
        if self.unit.is_leader() and self.app.status == restarting:
            self.app.status = ops.ActiveStatus()

    def _gen_environment(self) -> dict[str, str]:
        """Generate the environment dictionary used for the App.

        This method is useful to generate the environment variables to
        run actions against the workload container for subclasses.

        Returns:
            A dictionary representing the application environment variables.
        """
        return self._create_app().gen_environment()

    def _resolve_charm_config(self) -> dict[str, typing.Any]:
        """Resolve any secrets in the config."""
        charm_config = {k: config_get_with_secret(self, k) for k in self.config}
        return {
            k: v.get_content(refresh=True) if isinstance(v, ops.Secret) else v
            for k, v in charm_config.items()
        }

    def _create_charm_state(self) -> CharmState:
        """Create charm state.

        This method may raise CharmConfigInvalidError.

        Returns:
            New CharmState
        """
        config = self._resolve_charm_config()
        return CharmState.from_charm(
            charm_dir=self.charm_dir,
            config=config,
            framework=self._framework_name,
            framework_config=self.get_framework_config(),
            config_options=self._paas_config.config,
            secret_key=self._secret_key,
            peers=self._peers,
            integration_requirers=IntegrationRequirers(
                databases=self._database_requirers,
                oauth=self._oauth,
                ingress=self._ingress,
            ),
            custom_relations=self._custom_relations,
            template_relations=self._template_relations,
            base_url=self._base_url,
            env_templates=self._paas_config.env,
            app_name=self.app.name,
        )

    @property
    def _base_url(self) -> str:
        """Return the base_url for the service.

        This URL will be the ingress URL if there is one, otherwise it will
        point to the K8S service.
        """
        if self._ingress.url:
            return self._ingress.url
        return f"http://{self.app.name}.{self.model.name}:{self._workload_config.port}"

    def _on_update_status(self, _: ops.HookEvent) -> None:
        """Handle the update-status event."""
        if (
            self._database_migration.get_status() == DatabaseMigrationStatus.FAILED
            or self._restart_state.stopped
        ):
            self._reconcile()
        # Sometimes the ingress library doesn't properly handle pod
        # restarts,which can cause the IP field inside the ingress
        # relation data to become stale, resulting in ingress failures.
        # As a workaround, force refresh the ingress relation data
        # (especially the ip field) on every update status.
        for ingress, _port in self._ingresses.values():
            ingress._publish_auto_data()

    def _reconcile_with_migrations(self, _: DatabaseRequiresEvent) -> None:
        """Handle an event that requires re-running migrations."""
        self._reconcile(rerun_migrations=True)

    def _reconcile_without_migrations(self, _: ops.EventBase) -> None:
        """Handle a lifecycle or relation event without explicitly re-running migrations."""
        self._reconcile()
