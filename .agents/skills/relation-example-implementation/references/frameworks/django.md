# Django

| Item | Value |
| --- | --- |
| Example charm | `examples/django/charm`, artifact `django-k8s` |
| Sample app | `examples/django/django_app`, rock `django-app` |
| Dependencies | `requirements.txt`, pinned with `==`; no lock file |
| Routes | views in `django_app/testing/views.py`, URLs in `django_app/django_app/urls.py` |
| Status endpoint to copy | none yet: write a view like `user_count`, and add `path("<relation>/status", ...)` |
| Environment endpoint | `/environ` |
| Charm-level tests | charm class `DjangoCharm`, Pebble service `django` |
| Juju-level tests | fixture `django_app`, port 8000 |
| Runtime | Python 3.14, from the rock base `ubuntu@26.04` |

Paths that you may edit: `examples/django/charm/` and `examples/django/django_app/`.

## Commands

To add a dependency, add `<name>==<version>` to `requirements.txt`.

Local checks, from `examples/django/django_app`:

```bash
python3 -m py_compile django_app/testing/views.py django_app/django_app/urls.py
uv pip compile requirements.txt --python-version 3.14 --quiet > /dev/null
```

## Pitfalls

- `django_app` and `django_async_app` share the example charm. Relation tests use `django_app`;
  leave `django_async_app` alone.
- Return plain text: `HttpResponse("SUCCESS")`, or `HttpResponse("FAILURE", status=500)`.
- When this was written, the example charm had `paas-config.yaml` but didn't pack it. Packing it
  turns on `framework_logging_format: json`, `metrics-port: 9102`, `metrics-path` and extra
  Prometheus `scrape_configs`.
