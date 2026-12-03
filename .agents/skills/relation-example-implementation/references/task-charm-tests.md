# Task: charm-level tests

Write `ops.testing` tests that run each target framework's example charm with the relation. They
check that relation events lead to the right status and workload environment, without Juju.

Paths that you may edit: `tests/unit/`. You're the only task that runs tox now.

Attempt limit: 2 failed attempts at the same failure, then return `blocked` (`worker.md`). The main agent counts the attempts across workers and stops after 10.

## 1. Where the tests go

- **Generic frameworks** (Flask, Django, FastAPI, Go, ExpressJS): add one test per behavior to
  `tests/unit/general/test_integrations.py`, parametrized over the target charm classes, like
  `test_smtp_relation`:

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
  def test_<relation>_relation(charm_type, framework, context_factory, framework_state_factory):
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
- **Spring Boot:** add tests to `tests/unit/springboot/test_integrations.py` with the
  `springboot_context` and `base_state` fixtures. The service is `spring-boot`. Also test the static
  `_generate_<relation>_env` directly, and add the relation to
  `test_integration_mappers_without_relation_data`.
- Leave the relation class's own unit tests, `tests/unit/general/test_<relation>.py`, alone unless
  the class changed. Here, test the wiring through the charm: events, status and the workload
  environment.

## 2. Cases to cover

Skip the cases that don't apply to the relation. For generic frameworks, parametrize each case over
the charm classes instead of writing one test per framework.

1. **Names (Spring Boot):** `_generate_<relation>_env` turns full relation data into exactly the
   expected properties, and returns nothing without data.
2. **Ready relation:** with complete provider data, the charm is active and the workload
   environment has exactly the expected variables. Filter the environment by the relation's prefix
   and compare whole dictionaries, so that extra or missing variables fail. Parametrize the
   optional provider fields, present and absent.
3. **Request:** if the relation sends something, such as settings from `paas-config.yaml`, run
   `relation_created` on the leader and check that the local app data bag holds exactly that.
4. **Data in steps:** if the provider shares its data in several events, such as credentials first
   and the CA later, the charm stays blocked with the relation's message until the data is
   complete, then becomes active with the variables.
5. **Changed data:** new remote data updates the variables.
6. **Broken relation:** after `relation_broken`, the charm stays active and the variables are gone.
7. **Migrations:** if an event reruns migrations, such as a created database or index, migrations
   run again with the new variables. Mount `/tmp/paas-charm` so that the migration status survives
   between events. `test_migrations_run_second_time_s3_integrated` and
   `test_opensearch_integration_reruns_migrations_when_index_created` show how.
8. **Settings, when the relation reads `paas-config.yaml`:**
   - No file, and a file without the section: the charm fails to start with `PaasConfigError`.
   - One case per validation rule: an empty value, a value that isn't allowed, a missing key, a
     misspelled key such as `_` for `-`, and an unknown key. Each fails with a `PaasConfigError`
     that names the setting.
9. **Invalid provider data:** the charm is blocked with a message that names the relation, if the
   class validates the data, as SMTP's does.
10. **No relation:** the charm is active and has none of the variables, like
    `test_smtp_not_activated`.
11. **Registration:** `test_builtin_relations` lists the class.

## 3. paas-config.yaml in tests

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

## 4. ops.testing tips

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

## 5. Run

Run the new tests first, then the whole suite. Coverage must stay at 90% or more:

```bash
tox -e unit -- tests/unit/general/test_integrations.py -k <relation>
tox -e unit -- tests/unit/springboot/test_integrations.py -k <relation>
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

- `tests`: for each new test, its ID, its frameworks, and the arrange, act and assert lines of its
  docstring.
