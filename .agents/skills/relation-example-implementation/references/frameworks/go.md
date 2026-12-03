# Go

| Item | Value |
| --- | --- |
| Example charm | `examples/go/charm`, artifact `go-k8s` |
| Sample app | `examples/go/go_app`, rock `go-app` |
| Dependencies | `go.mod` and `go.sum` |
| Routes | `main.go`: handlers are methods of `mainHandler`, registered with `mux.HandleFunc` |
| Status endpoint to copy | `/rabbitmq/status` (`serveRabbitMQ`) |
| Environment endpoint | none |
| Charm-level tests | charm class `GoCharm`, Pebble service `go` |
| Juju-level tests | fixture `go_app`, port 8080 |
| Runtime | `go 1.23.0` and `toolchain go1.24.2` in `go.mod`; the rock builds with the go-framework extension |

Paths that you may edit: `examples/go/charm/` and `examples/go/go_app/`.

## Commands

To add a dependency, from `examples/go/go_app`, run `go get <module>@<version>`, use the module in
the code, then run `go mod tidy`. If `go get` raises the `go` or `toolchain` line in `go.mod`, say
so in `deviations`: the library needs a newer Go than the app declares.

Local checks, from `examples/go/go_app`:

```bash
go vet ./...
gofmt -l .
```

`gofmt -l` prints nothing when the code is formatted. `go vet` compiles the code without writing a
binary. Don't run `go build`, which leaves a `go-app` binary in the tree.

## Pitfalls

- `main()` reads each service's variables with `os.Getenv` and stores them in `mainHandler`, and
  handlers connect when they serve a request. Do the same, so that the app starts without the
  relation.
- When this was written, the example charm had `paas-config.yaml` (`port: 8080`,
  `metrics-port: 8080`) but didn't pack it.
