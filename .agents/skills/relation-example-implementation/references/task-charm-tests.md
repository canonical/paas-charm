# Task: charm-level tests

Write `ops.testing` tests that run each target framework's example charm with the relation. They
check that relation events lead to the right status and workload environment, without Juju.

Paths that you may edit: `tests/unit/`, only for the plan's `charm_tests` and the tests that the change breaks. You're the only task that runs tox now.

Attempt limit: 2 failed attempts at the same failure, then return `blocked` (`worker.md`). The main agent counts the attempts across workers and stops after 10.

## 1. What to write

Write exactly the cases in the plan's `charm_tests`, which the user approved. Each entry names a
test as `<file>::<function>`, and either:

- `id`: add a `pytest.param(..., id="<id>")` case to that existing parametrized test. Follow the
  neighbouring cases. For example, a built-in relation's environment goes to
  `test_custom_relation_environments` in `tests/unit/general/test_integrations.py`:

  ```python
  pytest.param(
      OpenSearchRelation._generate_opensearch_env(
          PaaSOpenSearchRelationData.model_validate({...})
      ),
      {"OPENSEARCH_ENDPOINTS": ..., ...},
      id="OpenSearch",
  ),
  ```

- `behavior`: write that new test, for a behavior that is special to the relation. For generic
  frameworks, put it in `tests/unit/general/test_integrations.py`, parametrized over the charm
  classes like `test_smtp_relation`:

  ```python
  @pytest.mark.parametrize(
      "charm_type, framework",
      [
          pytest.param(FlaskCharm, "flask", id="flask"),
          pytest.param(DjangoCharm, "django", id="django"),
          pytest.param(FastAPICharm, "fastapi", id="fastapi"),
          pytest.param(GoCharm, "go", id="go"),
          pytest.param(ExpressJSCharm, "expressjs", id="expressjs"),
      ],
  )
  def test_<relation>_<behavior>(charm_type, framework, context_factory, framework_state_factory):
      """
      arrange: ...
      act: ...
      assert: ...
      """
      relation = testing.Relation(
          endpoint="<relation>", interface="<interface>", remote_app_data=<RELATION_DATA>
      )
      state_dict = framework_state_factory(charm_type)
      state_dict["relations"].append(relation)
      context = context_factory(charm_type)
      out = context.run(context.on.relation_changed(relation), testing.State(**state_dict))

      assert out.unit_status == testing.ActiveStatus()
      environment = out.get_container("app").plan.services[framework].environment
  ```

  `framework_state_factory(charm_type)` returns a fresh state dictionary with `leader`, `secrets`,
  `relations` (peers, plus PostgreSQL for the frameworks that require it), `containers`, `config`
  and `model`. Append to it.

Spring Boot has its own entries, in `tests/unit/springboot/test_integrations.py`, as section 2
describes.

Don't add other tests. If you find a behavior that no planned case covers and that you think
needs a test, return `needs-decision` with the case that you propose, instead of writing it.

You may also fix existing tests that the examples' change breaks, such as a test that reads an
example's `paas-config.yaml` with its own `relation_interfaces`. Say so in `deviations`.

## 2. Spring Boot

Spring Boot doesn't share the generic tests. Its charm sets Spring properties instead of the
generic variables, through its own subclass (`Spring<Name>Relation` in
`src/paas_charm/springboot/charm.py`) or its own mapper, and
`tests/unit/springboot/test_integrations.py` has no relation-common parametrized test like
`test_custom_relation_environments`. So when Spring Boot is a target, it gets tests of its own for
the same things that the generic frameworks' entries cover. The plan lists them in `charm_tests`
like the others:

| What the generic frameworks cover with | Spring Boot test |
| --- | --- |
| a case in `test_custom_relation_environments` or `test_generate_integration_environments` | `test_<relation>_environment`: the subclass's `_generate_<relation>_env`, or the mapper, turns full relation data into exactly the expected properties. Also add the relation to `test_integration_mappers_without_relation_data`: no data gives no properties |
| the charm wiring that every built-in relation shares, tested through other relations | `test_<relation>_integration`: with a ready relation, the charm is active and the `spring-boot` service has exactly the relation's properties. Parametrize the optional provider fields, present and absent |
| a `behavior` entry, such as the CA arriving after the credentials | the same behavior, as `test_<relation>_integration_<behavior>` |

The relation's settings in `paas-config.yaml` and its own class are framework-independent; their
cases in `test_paas_config.py` and `tests/unit/general/test_<relation>.py` cover Spring Boot too.

Use the `springboot_context` and `base_state` fixtures; `base_state` is a fresh state dictionary
like `framework_state_factory`'s. Read the properties with a small helper, as
`_opensearch_properties` does, and compare whole dictionaries. Before writing, check what the file
has already: a relation that Spring Boot supported first may have all of these.

## 3. Behaviors that may be special

For reference when a `behavior` entry names one:

- **Data in steps:** the provider shares its data in several events, such as credentials first
  and the CA later. The charm stays blocked with the relation's message until the data is
  complete, then becomes active with the variables.
- **Migrations:** an event reruns migrations, such as a created database or index. Mount
  `/tmp/paas-charm` so that the migration status survives between events.
  `test_migrations_run_second_time_s3_integrated` shows how.
- **Request:** the relation sends something, such as settings from `paas-config.yaml`. Run
  `relation_created` on the leader and check the local app data bag.

## 4. paas-config.yaml in tests

`context_factory(charm_type, ...)` controls what the charm reads:

| Argument | The charm reads | Use it to test |
| --- | --- | --- |
| none | the example's `paas-config.yaml` from the source tree | normal behavior |
| `paas_config=PaasConfig(...)` | a validated object | valid settings |
| `paas_config_yaml="..."` | that text, written as the charm's file and read by the real `read_paas_config` | invalid settings |
| `no_paas_config_file=True` | no file | a missing file |

- Modules import `read_paas_config` by name, so `context_factory` patches it where each module
  looks it up: `paas_charm.charm.read_paas_config`, and every relation module that calls it, such
  as `paas_charm.opensearch.read_paas_config`. For a new relation module that reads the file, add
  it to that list.
- When a test passes its own `PaasConfig` without the relation's section and the charm declares the
  endpoint, `_resolve_paas_config` adds the example's section. That keeps existing tests working
  after an example declares the endpoint. For a new section, extend that function rather than
  editing existing tests.
- Run the whole unit suite after an example declares the endpoint: every test of that framework now
  loads the relation.
- Keep the `conftest.py` changes small. Return `needs-decision` before adding fixture parameters or
  refactoring existing tests.

## 5. ops.testing tips

- **Provider secrets:** add `testing.Secret(tracked_content={...})` to the state's `secrets`, and
  put the secret IDs in `remote_app_data` under the keys that the requirer library reads.
  `data_interfaces` uses keys such as `secret-user` and `secret-tls`.
- **data_interfaces requirers** compare the provider data with a JSON snapshot in
  `local_unit_data["data"]`, saved during the previous `relation_changed` event. To make one field
  arrive on its own, put the earlier data in that snapshot.
- **Chaining events:** pass the previous output state to the next `context.run`. To change a
  relation, use `dataclasses.replace(out.get_relation(relation.id), remote_app_data=...)` and
  replace it in `out.relations`.
- **Charm exceptions** surface as `testing.errors.UncaughtCharmError`. Assert on
  `exc_info.value.__cause__`.
- **Workload environment:** `out.get_container("app").plan.services[<service>].environment`.
- **Commands in the workload:** declare `testing.Exec(command)` in the container's `execs`, and
  read `context.exec_history["app"]`.

## 6. Run

Run the new tests first, then the whole suite. Coverage must stay at 90% or more:

```bash
tox -e unit -- <each file in charm_tests>
tox -e unit
```

The `unit` environment starts with `sudo snap install charmcraft`. Without sudo, create it with
`tox -e unit --notest`, run pytest directly, and say so in `checks`:

```bash
PYTHONPATH=.:examples/flask/charm/src:examples/flask/charm/lib:src \
  .tox/unit/bin/python -m pytest tests/unit -q -p no:cacheprovider
```

The Snap Store is occasionally unavailable, and then `tox -e unit` fails in
`sudo snap install charmcraft`. It isn't a failure of your tests, and it doesn't count as an
attempt. Stop and return `snap-store-unavailable`, as `worker.md` says.

Style:

- `arrange:`, `act:` and `assert:` docstrings.
- `pytest.param(..., id="...")` for cases.
- UPPER_CASE module constants for relation data.
- Small `_helpers` with docstrings.
- The type-annotation style of the file that you edit.

## Report

- `tests`: for each `charm_tests` entry, the test ID with its new case, and for a new test, its
  frameworks and the arrange, act and assert lines of its docstring.
