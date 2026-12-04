# Task: one framework's example charm and sample app

Add the relation to one framework's example charm and sample app. Your prompt names the framework,
the relation and the plan file. If it names a reference implementation, which is another
framework's finished work, follow its structure and style.

Read the framework's card first: `<skill-dir>/references/frameworks/<framework>.md`. It lists the
paths, commands and pitfalls, and the paths that you may edit.

Attempt limit: 2 failed attempts at the same failure, then return `blocked` (`worker.md`). The main agent counts the attempts across workers and stops after 10.

## 1. Example charm

Declare the endpoint with the endpoint script. It reads the interface, the limit, the charm library
and the `paas-config.yaml` section from the plan. Run it with `--dry-run` first to see the diff,
then without:

```bash
python3 <skill-dir>/scripts/add_endpoint.py --relation <relation> --frameworks <framework> --dry-run
```

It declares the endpoint as optional, with `limit: 1` unless the plan's `limit` is null, adds the
charm library, appends the `paas-config.yaml` section and adds the `config` part that packs the
file. It copies each file's formatting, and validates the result with paas-charm's `PaasConfig`
model.

- When it packs `paas-config.yaml` for the first time, it lists the settings that this turns on.
  Report them in `newly_packed`.
- After adding a charm library, run `charmcraft fetch-libs` in the example charm's directory,
  because git ignores `lib/`.
- Relation settings live under the top-level `relations:` key of `paas-config.yaml`. When that key
  exists already, as for `oidc`, the script adds the relation under it.
- If the script says that `paas-config.yaml` fails `PaasConfig` because the interface "does not
  accept settings", the checkout's `src/paas_charm` doesn't have the relation's settings model:
  return `needs-decision`.
- If the script stops with an error, don't edit the files by hand. Return `needs-decision` with
  the error.

## 2. Sample app

Add the client dependency and a status endpoint.

- **Response:** `GET <endpoint>`, from the plan, answers 200 `SUCCESS` after a real round trip to
  the provider, and 500 `FAILURE` otherwise, logging the error. Follow the app's other status
  endpoints. The Juju test compares the body exactly, so return plain text with nothing added:
  no JSON quoting (FastAPI: `PlainTextResponse`) and no trailing newline (Go: `WriteHeader` and
  `fmt.Fprint`, not `http.Error`).
- **Index, bucket or other resource names:** when the provider creates the resource that the
  relation requests, but the plan's check uses another name, create the resource if it's missing
  and accept that another unit has just created it.
- **Client configuration:** build the client only from the names that the charm sets, which the
  plan lists.
- **Request:** run the plan's `check`, using the smallest operation that proves the relation works.
  Read when the provider exposes a read; otherwise write, publish or send through the provider. Keep
  it idempotent, because the endpoint can be called several times: reuse one key, object or message,
  and create the resource when it's missing.
- **Startup without the relation:** the app must start and serve its other endpoints without the
  relation, because other tests deploy it without one. Create the client lazily or conditionally.
- **Values that the charm doesn't pass:** hard-code them in the app as a named constant or setting,
  the way charm developers can't change an upstream app's settings. Use the same value as
  `paas-config.yaml`, such as an index name.
- **TLS:** trust the provider's CA from what the charm passes. Never turn off certificate checks.
  Check that the client actually uses each TLS option that you set: some clients ignore options
  when they get an SSL context, and warn on every connection (`opensearch-py` ignores
  `verify_certs` next to `ssl_context`). Leave out the ignored options.
- **Dependency:** pin the plan's version the way the manifest pins its other dependencies, and
  update the lock file with the card's command.

## 3. Check

1. Run the card's local checks.
2. Run `python3 <skill-dir>/scripts/check_progress.py --relation <relation> --frameworks
   <framework>`. Your task, `framework:<framework>`, must be `done`.

Some problems only show when the rock runs in the VM. The card lists the known ones.

## Return needs-decision when

- The app already has a convention for this kind of service that differs from the plan's endpoint.
- The plan's library can't be configured from the plan's names alone, or doesn't support the
  runtime.
- The relation needs a value that neither the charm nor a constant can provide.

## Done when

- [ ] The example charm declares the endpoint as the plan says, and packs the requirer library.
- [ ] If the relation has settings, `paas-config.yaml` has a valid section, and the charm packs it.
- [ ] The sample app has the dependency, pinned and locked, and the status endpoint.
- [ ] The app starts without the relation.
- [ ] The card's local checks pass.

## Report

- `dependency`: the name and version.
- `endpoint`: the file and route that serve it.
- `newly_packed`: the settings that packing `paas-config.yaml` turned on, if any.
