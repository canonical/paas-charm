# ExpressJS

| Item | Value |
| --- | --- |
| Example charm | `examples/expressjs/charm`, artifact `expressjs-k8s` |
| Sample app | `examples/expressjs/app`, rock `expressjs-app`; `rockcraft.yaml` is in `examples/expressjs` |
| Dependencies | `package.json`, with `^` and `~` ranges, and `package-lock.json` |
| Routes | `routes/*.js`, mounted in `app.js` |
| Status endpoint to copy | `/:dbType/status` in `routes/index.js` |
| Environment endpoint | `/env` |
| Charm-level tests | charm class `ExpressJSCharm`, Pebble service `expressjs` |
| Juju-level tests | fixture `expressjs_app`, port 8080 |
| Runtime | Node 22, the `nodejs` package of the build base `ubuntu@26.04`; `rockcraft.yaml` doesn't set `npm-node-version` |

Paths that you may edit: `examples/expressjs/charm/` and `examples/expressjs/app/`.

## Commands

To add a dependency, from `examples/expressjs/app`:

```bash
npm install --package-lock-only --no-audit --no-fund <package>@<version>
```

It updates `package.json` and `package-lock.json` without creating `node_modules`, which git
doesn't ignore.

Local checks, from `examples/expressjs/app`:

```bash
node --check <each file that you changed>
npm ls --package-lock-only <package>
```

## Pitfalls

- `routes/index.js` serves a catch-all `/:dbType/status` that answers 400 for anything but
  `postgresql`. Add a branch for the relation there, or mount a dedicated router in `app.js` before
  `app.use("/", indexRouter)`.
- If a `node_modules` directory appears, delete it before you finish.
- When this was written, the example charm had `paas-config.yaml` (`port`, `metrics-port: 9464`,
  `metrics-path`) but didn't pack it.
