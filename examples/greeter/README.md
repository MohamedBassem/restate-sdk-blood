# Greeter

This service calls a virtual object that counts greetings by name. The example directory contains the whole project, including the SDK dependency and lockfile.

Use Blood 0.0.19 on macOS arm64 or Linux x86-64 (glibc). Start a local `restate-server`, then run these commands from this directory in another terminal.

```sh
blood pkg fetch
blood build -o target/greeter
./target/greeter
```

In a separate terminal, register the endpoint and greet Ann twice.

```sh
restate deployments register http://localhost:9080
curl localhost:8080/Greeter/greet --json '"Ann"'
curl localhost:8080/Greeter/greet --json '"Ann"'
```

On a fresh server the replies end in `1.` and `2.`. Try another name to start a separate counter.
