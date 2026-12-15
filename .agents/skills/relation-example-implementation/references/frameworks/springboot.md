# Spring Boot

| Item | Value |
| --- | --- |
| Example charm | `examples/springboot/charm`, artifact `spring-boot-k8s` |
| Sample app | `examples/springboot/spring-boot_app`, rock `paas-spring-boot-app` |
| Dependencies | `pom.xml`, with an explicit `<version>` for each; no lock file |
| Routes | controllers in `src/main/java/com/canonical/sampleapp/web/rest/*Controller.java` |
| Settings | `src/main/resources/application.properties` |
| Status endpoint to copy | `OpenSearchController` or `S3Controller` |
| Environment endpoint | `/env` |
| Charm-level tests | charm class `SpringBootCharm`, Pebble service `spring-boot` |
| Juju-level tests | fixture `spring_boot_app`, port 8080 |
| Runtime | Java 21 (`java.version` in `pom.xml`) and Spring Boot 3.5.1 (the parent POM) |

Paths that you may edit: `examples/springboot/charm/`, `examples/springboot/spring-boot_app/`,
`src/paas_charm/springboot/charm.py`, and `test_builtin_relations` in
`tests/unit/springboot/test_charm.py`.

## Spring Boot property names

Do this before the example charm and the sample app. Spring Boot reads properties such as
`spring.data.valkey.host`, so paas-charm renames the relation's variables in
`src/paas_charm/springboot/charm.py`. Skip this part when the progress check shows that Spring Boot
registers a `Spring<Name>Relation`, or when a function on `SpringBootApp` already maps a wired
integration.

- **Built-in relation:** add a `Spring<Name>Relation` subclass that overrides the static
  `_generate_<name>_env`, and list it in `Charm.builtin_relations` instead of the generic class.
  Override `gen_environment` instead when the relation needs a side effect, as `SpringSamlRelation`
  does.
- **Wired integration:** assign a `generate_<x>_env` function on `SpringBootApp`.
- Use the property names in the plan, `frameworks.springboot.properties`. Pass TLS material the way
  the library supports, such as an SSL bundle.
- `test_builtin_relations` asserts both lists. Update it, and keep Spring Boot's list in the same
  order as `PaasCharm.builtin_relations`. Then run
  `.tox/unit/bin/python -m pytest tests/unit/springboot/test_charm.py -k builtin_relations
  -p no:cacheprovider -q`.
- If a Spring class exists already and its names differ from the plan's, return `needs-decision`:
  renaming properties breaks existing charms.

The charm-level tests of the names belong to the later charm-tests task.

## Commands

To add a dependency, add a `<dependency>` to `pom.xml` with an explicit `<version>`, like the
others.

Local checks: Java and Maven may be missing on the host. If `mvn` exists, run `mvn -q test` in
`examples/springboot/spring-boot_app`. Otherwise, say in `checks` that the rock build in the VM is
the first build. That build runs the Java tests, such as `ValkeyConditionTest`.

## Pitfalls

- Create the controller only when the relation's properties exist, with `@ConditionalOnProperty`,
  as `S3Controller` and `OpenSearchController` do. Without such a controller, `/<relation>/status`
  falls through to the catch-all `/{dbApp}/status` of `SQLController` and returns `FAILURE`.
- Let the starter configure the client from the properties. Don't build the client by hand, so that
  a wrong property name fails the test.
- A library can switch on Spring Boot auto-configuration that crashes the app. With
  `spring-data-opensearch-starter`, `Application.java` had to exclude the Elasticsearch
  auto-configuration. The charm stays active while the app crash-loops.
- Put the values that the charm doesn't pass in `application.properties` under
  `sampleapp.<relation>.*`, like `sampleapp.opensearch.index`.
- The example charm already packs `paas-config.yaml`.
