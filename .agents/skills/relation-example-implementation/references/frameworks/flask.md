# Flask

| Item | Value |
| --- | --- |
| Example charm | `examples/flask/charm`, artifact `flask-k8s` |
| Sample app | `examples/flask/test_rock`, rock `test-flask` |
| Dependencies | `requirements.txt`, pinned with `==`; no lock file |
| Routes | `app.py` |
| Status endpoint to copy | `/valkey/status` (`valkey_status`) |
| Environment endpoint | `/env` |
| Charm-level tests | charm class `FlaskCharm`, Pebble service `flask` |
| Juju-level tests | fixture `flask_app`, port 8000 |
| Runtime | Python 3.14, from the rock base `ubuntu@26.04` |

Paths that you may edit: `examples/flask/charm/` and `examples/flask/test_rock/`.

## Commands

To add a dependency, add `<name>==<version>` to `requirements.txt`, next to related libraries.

Local checks, from `examples/flask/test_rock`:

```bash
python3 -m py_compile app.py
uv pip compile requirements.txt --python-version 3.14 --quiet > /dev/null
```

The second command checks that the pins resolve together.

## Pitfalls

- The `flask_app` fixture deploys `test_rock`. Leave `test_db_rock` and `test_async_rock` alone.
- Status routes return the text `SUCCESS`, or `FAILURE` with status 500, and log the error.
- The example charm already packs `paas-config.yaml`.
