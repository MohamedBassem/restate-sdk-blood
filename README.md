# Restate SDK for Blood

Write [Restate](https://restate.dev) services, virtual objects and workflows in [Blood](https://blood-lang.org/).

The protocol work happens in [`restate-sdk-shared-core`](https://github.com/restatedev/sdk-shared-core), the Rust state machine behind Restate's Python, Rust and other SDKs. This repository adds a small C interface to it, and a Blood package with the durable calls, an HTTP/2 server and a derive.

This is an experiment on a pre-alpha language. It works with Blood 0.0.19, shared core 9.0.0 and Restate server 1.8.1, on macOS arm64. I haven't tried anything else.

```blood
namespace greeter

@derive(restate.Object)
pub shareable service Counter {
    fn add(mut ctx: restate.ObjectContext, delta: i64) -> i64 fails { restate.Error };
    fn get(mut ctx: restate.SharedObjectContext) -> i64 fails { restate.Error };
}

layer Counter.Live: Counter needs { restate.Runtime } {
    fn add(mut ctx: restate.ObjectContext, delta: i64) -> i64 fails { restate.Error } {
        let count = (ctx.get<i64>("count")? ?? 0) + delta
        ctx.set("count", count)?
        count
    }
    fn get(mut ctx: restate.SharedObjectContext) -> i64 fails { restate.Error } { ctx.get<i64>("count")? ?? 0 }
}

fn main() fails { std.sys.IoError } {
    provide {
        std.sys.Host, std.tasks.PoolTasks, restate.Core, restate.Runtime.Native, restate.Dispatch.None,
        Counter.Live, Counter.Bind,
    } {
        restate.serve(restate.Options.port(9080))?
    }
}
```

## Run the example

You need Blood 0.0.19, a Rust toolchain and `restate-server`.

```sh
./scripts/build-core.sh                       # builds the Rust part into pkg/restate/lib
blood build examples/greeter -o target/greeter
./target/greeter &

restate-server &
restate deployments register http://localhost:9080
curl localhost:8080/Greeter/greet --json '"Ann"'
```

[`examples/signup`](examples/signup/main.blood) is a workflow that waits up to a day for a verification code.

For your own service, copy `examples/greeter` and rename it. It has to be a member of this workspace, because Blood can't fetch the Rust archive as part of a Git dependency. Its `package.blood` needs `allow_ffi: true` on the `restate` dependency, and the services themselves don't need FFI rights.

## Write handlers

Put a derive on a Blood `service`, then implement it in a layer.

A handler's context type says how it runs and what it may do. Anything else doesn't compile, such as writing state from a shared handler.

| Derive | Handler | Context | Adds to the durable calls |
| --- | --- | --- | --- |
| `@derive(restate.Service)` | any, in parallel | `Context` | |
| `@derive(restate.Object)` | one at a time per key | `ObjectContext` | key, state |
| | alongside others | `SharedObjectContext` | key, read-only state |
| `@derive(restate.Workflow)` | `run`, once per key | `WorkflowContext` | key, state, promises |
| | the others | `SharedWorkflowContext` | key, read-only state, promises |

The last four wrap a plain `Context` as `ctx.base`. State and promises are on `ctx` itself, and everything else goes through `base`:

```blood
fn remind(mut ctx: restate.ObjectContext) fails { restate.Error } {
    ctx.set("reminded", true)?
    ctx.base.sleep(std.time.seconds(60))?
    let _ = Counter.Client.add(mut ctx.base, ctx.key(), 1)?
}
```

A helper function that takes `mut ctx: restate.Context` therefore works from every handler.

A handler takes its context and at most one input. Inputs and outputs travel as JSON, so your structs need `@derive(std.Json)`. `@restate.name(is: "...")` sets the public name of a service or handler. The derive refuses names that Restate wouldn't accept.

For a service `T`, the derive writes:

| Generated | What it does |
| --- | --- |
| `T.Bind` | the layer that adds `T` to the endpoint |
| `T.Client.op(mut ctx, input)` | calls a handler and waits |
| `T.Start.op(mut ctx, input)` | calls a handler and returns a `Call` to wait on later |
| `T.Send.op(mut ctx, input)` | sends a one-way message |
| `T.Target.op()` | names a handler, for `ctx.send_after` and idempotency keys |

Here `ctx` is a plain `Context`. Objects and workflows take the key before the input, as in `Counter.Client.add(mut ctx, "ann", 1)?`.

## Durable calls

| For | Use |
| --- | --- |
| Side effects | `run`, `run_result`, `run_result_with` |
| Time | `sleep`, `timer` |
| Other handlers | `call`, `start_call`, `send`, `send_after`, `cancel`, `attach`, `id_of` |
| Outside events | `awakeable`, `resolve_awakeable`, `reject_awakeable` |
| Several at once | `wait`, `wait_unit`, `wait_timer`, `wait_any`, `wait_all` |
| Repeatable randomness | `random_u64`, `random_uuid` |

These are on `Context`. The keyed contexts add:

| For | Use |
| --- | --- |
| The key | `key` |
| State | `get`, `state_keys`, and where it is writable `set`, `clear`, `clear_all` |
| Workflow promises | `promise`, `peek_promise`, `resolve_promise`, `reject_promise` |

`run` is for closures that can't fail. `run_result` takes one that returns a `Result`:

```blood
let receipt = ctx.run_result_with<str>("charge", restate.RetryPolicy.attempts(5)) { try charge(card) }?
```

## Errors

`restate.Error` has three variants.

- `Terminal { code, message }` ends the invocation. The caller sees the code and message.
- `Retryable { message, after_ms }` makes Restate run the handler again.
- `AttemptEnded` means this attempt is over, usually because Restate suspended it. Only the SDK raises it.

When you catch errors to compensate, match `Terminal` and pass the rest on. If you swallow `AttemptEnded`, your compensation runs on every suspension.

```blood
try { Payments.Client.charge(mut ctx, order)? } catch {
    restate.Error.Terminal { message, .. } => refund(mut ctx, message)?,
    _ => ?,
}
```

## Known limits

- **A trap kills the process.** Blood can't catch an out-of-bounds index or an integer overflow, so one bad handler takes down every invocation in the process. Restate retries them once something restarts it. Run it under a supervisor.
- **An active attempt can hold a thread.** One connection runs up to `Options.max_concurrent` attempts at once, 200 by default. Blood's thread pool stops growing at about 256. Suspended invocations cost nothing.
- **No closures in a layer op that returns `str`.** Blood 0.0.19 refuses them with "a closure is second-class". Move the body to a plain function that `needs { restate.Runtime }` and call that. [`e2e/main.blood`](e2e/main.blood) does this in `gives_up`.
- **Cleartext HTTP/2 only.** Put a proxy in front for TLS. There is no HTTP/1.1 and no Lambda support.
- **JSON only.** Discovery doesn't include JSON schemas, so the Restate UI can't show the shape of your inputs. Per-handler timeouts and retention can't be set from code either.

To accept requests only from your own Restate server, pass its public key with `Options.port(9080).with_identity_key("publickeyv1_...")`.

## Test

```sh
cargo test --manifest-path core/Cargo.toml    # the C interface
blood test pkg/restate                        # manifest, names, derive
./scripts/refused.py                          # code that must not compile
blood build e2e -o target/e2e && ./scripts/e2e.py
```

`scripts/e2e.py` starts its own `restate-server` on free ports in a temporary directory and takes about 20 seconds. It also needs Python 3, `curl` and an `openssl` with Ed25519. It suspends invocations after 300 ms so that most cases also go through replay, and it stops and kills the endpoint with calls in flight.

## How it fits together

`core/` compiles to a static library. It keeps each invocation's state machine behind a `u64` handle and does no I/O.

In `pkg/restate`, `server.blood` gives each connection a task that owns the socket. Each running attempt gets a worker task, which talks to the connection through channels. `context.blood` holds the durable calls, and `keyed.blood` the contexts of objects and workflows. A call that has to wait blocks its worker until Restate answers or suspends the attempt, so handlers read as straight-line code.

`T.Bind` is an ordinary Blood layer that implements `restate.Dispatch` and also needs one. It answers for `T` and passes everything else to the layer below, which is how several services share an endpoint.
