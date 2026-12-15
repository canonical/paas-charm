# FastAPI

| Item | Value |
| --- | --- |
| Example charm | `examples/fastapi/charm`, artifact `fastapi-k8s` |
| Sample app | `examples/fastapi/fastapi_app`, rock `fastapi-app` |
| Dependencies | `requirements.txt`, pinned with `==`; no lock file |
| Routes | `app.py` |
| Status endpoint to copy | none yet: add `@app.get("/<relation>/status")` |
| Environment endpoint | none |
| Charm-level tests | charm class `FastAPICharm`, Pebble service `fastapi` |
| Juju-level tests | fixture `fastapi_app`, port 8000; `tests/integration/integrations/conftest.py` replaces the root fixture |
| Runtime | Python 3.14, from the rock base `ubuntu@26.04` |

Paths that you may edit: `examples/fastapi/charm/` and `examples/fastapi/fastapi_app/`.

## Commands

To add a dependency, add `<name>==<version>` to `requirements.txt`.

Local checks, from `examples/fastapi/fastapi_app`:

```bash
python3 -m py_compile app.py
uv pip compile requirements.txt --python-version 3.14 --quiet > /dev/null
```

## Pitfalls

- FastAPI answers with JSON by default, and the Juju-level test compares the body with `SUCCESS`.
  Return `PlainTextResponse("SUCCESS")`, or `PlainTextResponse("FAILURE", status_code=500)`.
- A blocking client inside an `async def` route blocks the event loop. Use a plain `def` route, or
  the library's async client.
- The example charm already packs `paas-config.yaml`.
