# Signup

This workflow prints a verification code and waits up to a day for the user to enter it. The example directory contains the whole project, including the SDK dependency and lockfile.

Use Blood 0.0.19 on macOS arm64 or Linux x86-64 (glibc). Start a local `restate-server`, then run these commands from this directory in another terminal.

```sh
blood pkg fetch
blood build -o target/signup
./target/signup
```

In a separate terminal, register the endpoint and start the workflow for user `ann`.

```sh
restate deployments register http://localhost:9081
curl localhost:8080/Signup/ann/run/send --json '{"name":"Ann","email":"ann@example.com"}'
```

Replace `CODE` with the code printed in the signup terminal. Keep the double quotes so the input is a JSON string.

```sh
curl localhost:8080/Signup/ann/verify --json '"CODE"'
curl localhost:8080/restate/workflow/Signup/ann/attach
```

The second request returns `true` if the code matched. To run the workflow again, use a new user ID in all three URLs.
