# flask-minimal

The main agent includes this framework only when the user names it. It tests that a charm with
minimal integrations starts.

| Item | Value |
| --- | --- |
| Example charm | `examples/flask-minimal/charm`, artifact `flask-minimal-k8s` |
| Sample app | `examples/flask-minimal/flask_minimal_app`, rock `flask-minimal-app` |
| Dependencies | `requirements.txt`, pinned with `==`; only Flask so far; no lock file |
| Routes | `app.py` |
| Status endpoint to copy | none yet: copy the shape of Flask's `/valkey/status` |
| Environment endpoint | `/env` |
| Charm-level tests | none: the charm isn't in `CHARM_ROOTS` in `tests/unit/conftest.py` |
| Juju-level tests | fixture `flask_minimal_app` in `tests/integration/integrations/conftest.py`, port 8000 |
| Runtime | Python 3.14, from the rock's build base `ubuntu@26.04` |

Paths that you may edit: `examples/flask-minimal/charm/` and
`examples/flask-minimal/flask_minimal_app/`.

## Commands

To add a dependency, add `<name>==<version>` to `requirements.txt`.

Local checks, from `examples/flask-minimal/flask_minimal_app`:

```bash
python3 -m py_compile app.py
uv pip compile requirements.txt --python-version 3.14 --quiet > /dev/null
```

## Pitfalls

- The example charm has no `paas-config.yaml`. When the relation has settings, the endpoint script
  creates the file and packs it.
- Its `charm-libs` block comes after `resources` in `charmcraft.yaml`. The endpoint script handles
  that.
