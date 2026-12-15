# Task: choose a client library

Find the library that a sample app uses to talk to the relation's provider. Your prompt names the
ecosystem (Python, Go, Node or Java), the frameworks that use it, the relation, the names that the
charm sets (environment variables, or Spring Boot properties) and the provider's server version.

You change no files.

1. Read the runtime version in the "Runtime" row of each framework's card,
   `<skill-dir>/references/frameworks/<framework>.md`.
2. List the libraries that can be configured from exactly the names that the charm sets. Prefer
   the provider's official client. For Spring Boot, look for the starter whose properties the charm
   sets, so that Spring configures the client.
3. Take the latest stable release that supports the runtime and the provider's server version.
   Check that the version exists in its registry: PyPI, the Go module proxy, npm or Maven Central.
   The sample app's manifest can pin the runtime lower than the card: check the release's own
   requirement against it, such as the `go` directive in the module's `go.mod` against the sample
   app's `go.mod`, and `requires_python` or `engines`. Take the latest release that fits without
   raising the sample app's runtime, and name the newer releases that don't fit in `rejected`.
4. Note how the client gets each value: endpoints, credentials and the TLS CA. Note the values that
   the charm doesn't pass, which the sample app hard-codes, and any known startup problem, such as
   Spring Boot auto-configuration that must be excluded.
5. Find what must exist on the provider before the status endpoint's check can pass. Read what the
   provider creates when the relation is made, such as the user, the database or the index that the
   relation requests, and what it doesn't. For each resource that the check needs and the relation
   doesn't create, such as a table, a bucket or a topic, note how to create it on the provider
   side, with the command or API call. The Juju test creates it before the assertion.

## Report

For the ecosystem:

- `library`: the name, version, registry URL and release date.
- `why`: why it fits, in one or two lines.
- `configuration`: how each name maps to the client's settings, and the values that the app
  hard-codes.
- `rejected`: the alternatives, and why you rejected them.
- `provisioning`: the resources that the check needs and the provider doesn't create on its own,
  each with how to create it on the provider side; `none` when the relation creates everything.
