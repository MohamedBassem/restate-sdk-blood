#!/usr/bin/env python3
"""Runs e2e/main.blood against a real restate-server (found on PATH) in a temporary directory.

Builds nothing: run scripts/build-core.sh and `blood build e2e -o target/e2e` first.
Usage: scripts/e2e.py [case ...]
"""
import json, os, pathlib, re, signal, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request, uuid
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
BINARY = ROOT / "target" / "e2e"


def free_ports(n):
    socks = [socket.socket() for _ in range(n)]
    for s in socks:
        s.bind(("127.0.0.1", 0))
    ports = [s.getsockname()[1] for s in socks]
    for s in socks:
        s.close()
    return ports


NODE, INGRESS, ADMIN, SDK, SIGNED = free_ports(5)


def http(port, path, body=None, headers=None, method=None, timeout=30):
    """Returns (status, decoded JSON or text)."""
    data = None if body is None else json.dumps(body).encode()
    h = dict(headers or {})
    if data is not None:
        h["content-type"] = "application/json"
    req = urllib.request.Request(f"http://127.0.0.1:{port}/{path}", data=data, headers=h, method=method or "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw.decode(errors="replace")


def call(path, body=None, **kw):
    return http(INGRESS, path, body, **kw)


def ok(path, body=None, **kw):
    status, got = call(path, body, **kw)
    assert status == 200, f"{path}: {status} {got}"
    return got


def key():
    return uuid.uuid4().hex


def eventually(check, seconds=15):
    end = time.time() + seconds
    while True:
        got = check()
        if got:
            return got
        assert time.time() < end, f"still {got!r} after {seconds}s"
        time.sleep(0.1)


def eq(got, want):
    assert got == want, f"got {got!r}, want {want!r}"


# ── Cases ────────────────────────────────────────────────────────────────────────────────────


def case_echo():
    p = {"left": "héllo \"q\" \n ☃", "right": [1, -2, 9007199254740993], "note": None}
    eq(ok("Suite/echo", p), p)
    eq(ok("Suite/echo", {**p, "note": "x"})["note"], "x")


def case_unit_and_rename():
    eq(call("Suite/nothing"), (200, ""))
    eq(ok("Suite/renamedHandler"), "ok")


def case_bad_input():
    status, got = call("Suite/echo", {"left": 1})
    eq(status, 400)
    assert "cannot decode JSON" in got["message"], got


def case_large_payload():
    text = "0123456789abcdef" * (5 * 1024 * 1024 // 16)
    assert ok("Suite/blob", text) == text, "5 MiB did not round-trip"


def case_sleep():
    start = time.time()
    eq(ok("Suite/nap", 700), "rested")
    assert time.time() - start >= 0.7


def case_terminal():
    status, got = call("Suite/terminal")
    eq((status, got["message"]), (418, "I'm a teapot"))
    eq(ok("Suite/catches"), "418 I'm a teapot")


def case_retries():
    eq(ok("Suite/flaky", 3), 4)
    eq(ok("Suite/flaky_run", 3), 4)


def case_run_failures():
    eq(ok("Suite/run_gives_up"), "gave up: always")
    status, got = call("Suite/run_terminal")
    eq((status, got["message"]), (402, "card declined"))


def case_replay():
    eq(ok("Suite/run_once"), 1)
    eq(ok("Suite/deterministic"), True)


def case_state():
    k = key()
    eq(ok(f"Store/{k}/get"), None)
    ok(f"Store/{k}/add", 2)
    ok(f"Store/{k}/put", "v")
    eq(ok(f"Store/{k}/add", 3), 5)
    eq(sorted(ok(f"Store/{k}/keys")), ["n", "v"])
    eq(ok(f"Store/{k}/count"), 5)
    eq(call(f"Store/{k}/wipe")[0], 200)
    eq((ok(f"Store/{k}/get"), ok(f"Store/{k}/keys")), (None, []))
    eq(ok("Store/a%20b/key_is"), "a b")


def case_calls():
    eq(ok("Suite/fan_out", 30), sum(range(30)))
    eq(ok("Suite/race"), 1)
    eq(ok("Suite/call_unit", key()), 0)
    eq(ok("Suite/idempotent", key()), 10)


def case_send():
    k = key()
    assert ok("Suite/send_later", k).startswith("inv_")
    eventually(lambda: ok(f"Store/{k}/count") == 1)
    eventually(lambda: ok(f"Store/{k}/count") == 11)


def case_cancel_and_attach():
    eq(ok("Suite/cancels")[:3], "409")
    eq(ok("Suite/attaches"), "rested")


def case_awakeable():
    for how in ("ingress", "reject", "handler"):
        k = key()
        with ThreadPoolExecutor(1) as pool:
            waiting = pool.submit(call, "Suite/awakeable", k)
            id = eventually(lambda: ok(f"Store/{k}/get"))
            if how == "ingress":
                call(f"restate/awakeables/{id}/resolve", "hi")
            elif how == "reject":
                http(INGRESS, f"restate/awakeables/{id}/reject", "no")
            else:
                call("Suite/resolve", id)
            status, got = waiting.result(20)
        if how == "reject":
            assert status == 500, (status, got)
        else:
            eq((status, got), (200, "hi" if how == "ingress" else "from a handler"))
    status, got = call("Suite/rejected")
    eq((status, got["message"]), (500, "nope"))


def case_workflow():
    k, r = key(), key()
    ok_send = lambda k: http(INGRESS, f"Approval/{k}/run/send")
    ok_send(k), ok_send(r)
    eq(ok(f"Approval/{k}/peek"), None)
    call(f"Approval/{k}/approve", "ann")
    eq(http(INGRESS, f"restate/workflow/Approval/{k}/attach", method="GET"), (200, "approved by ann"))
    eq(ok(f"Approval/{k}/peek"), "ann")
    eq(ok(f"Approval/{k}/notes"), [k, k, "asked"])
    call(f"Approval/{r}/refuse", "too pricey")
    status, got = http(INGRESS, f"restate/workflow/Approval/{r}/attach", method="GET")
    eq((status, got["message"]), (500, "too pricey"))


def case_headers():
    eq(ok("Suite/headers", headers={"x-test": "yes"}), "yes")


def case_concurrency():
    k = key()
    with ThreadPoolExecutor(64) as pool:
        naps = [pool.submit(ok, "Suite/nap", 300) for _ in range(300)]
        adds = [pool.submit(ok, f"Store/{k}/add", 1) for _ in range(200)]
        assert all(n.result(50) == "rested" for n in naps)
        eq(sorted(a.result(50) for a in adds), list(range(1, 201)))


def case_identity():
    """With an identity key, the endpoint serves this server's signed requests and nobody else's."""
    log = (TMP / "server.log").read_text()
    key = re.search(r"publickeyv1_\w+", log)
    assert key, "the server logged no identity key"
    discover = ["curl", "-s", "-o", os.devnull, "-w", "%{http_code}", "--http2-prior-knowledge", f"http://127.0.0.1:{SIGNED}/discover"]
    sdk = start_sdk(SIGNED, IDENTITY_KEY=key[0])
    try:
        eq(subprocess.run(discover, capture_output=True, text=True, timeout=10).stdout, "401")
        # A dry run signs and sends a discovery request without taking the services over.
        status, got = http(ADMIN, "deployments", {"uri": f"http://127.0.0.1:{SIGNED}", "dry_run": True})
        assert status in (200, 201), (status, got)
    finally:
        stop(sdk)
    wrong = start_sdk(SIGNED, IDENTITY_KEY="publickeyv1_AfQwmwfgEZhrWpvv8N52SHpRtZqGGaFr4AZN6qtYWSiY")
    try:
        status, got = http(ADMIN, "deployments", {"uri": f"http://127.0.0.1:{SIGNED}", "dry_run": True})
        assert status >= 400, (status, got)
    finally:
        stop(wrong)


def restart_case(sig):
    """In-flight work survives the endpoint going away and coming back."""
    global sdk
    with ThreadPoolExecutor(8) as pool:
        naps = [pool.submit(ok, "Suite/nap", 2000, timeout=50) for _ in range(8)]
        time.sleep(0.5)
        stop(sdk, sig)
        sdk = start_sdk(SDK)
        for n in naps:
            eq(n.result(50), "rested")


# ── Processes ────────────────────────────────────────────────────────────────────────────────


def wait_port(port, proc):
    for _ in range(200):
        assert proc.poll() is None, f"{proc.args[0]} exited with {proc.returncode}"
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.05)
    raise AssertionError(f"nothing listens on {port}")


def start_sdk(port, **env):
    p = subprocess.Popen([str(BINARY)], env={**os.environ, "PORT": str(port), **env})
    wait_port(port, p)
    return p


def stop(p, sig=signal.SIGTERM):
    p.send_signal(sig)
    code = p.wait(10)
    eq(code, 0 if sig == signal.SIGTERM else -sig)


def start_server(dir):
    config = dir / "restate.toml"
    pem = dir / "identity.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", pem], check=True)
    config.write_text(
        f'node-name = "e2e"\nlisten-mode = "tcp"\nbind-address = "127.0.0.1:{NODE}"\nadvertised-address = "http://127.0.0.1:{NODE}"\n'
        f'request-identity-private-key-pem-file = "{pem}"\n'
        f'[ingress]\nbind-address = "127.0.0.1:{INGRESS}"\n[admin]\nbind-address = "127.0.0.1:{ADMIN}"\n'
        # Suspend quickly, so sleeps and waits exercise replay.
        f'[worker.invoker]\ninactivity-timeout = "300ms"\n'
    )
    log = open(dir / "server.log", "w")
    p = subprocess.Popen(["restate-server", "--config-file", config, "--base-dir", dir / "data"], stdout=log, stderr=log)
    for port in (ADMIN, INGRESS):
        wait_port(port, p)
    return p


def main():
    global sdk, TMP
    cases = {n[5:]: f for n, f in globals().items() if n.startswith("case_")}
    cases = {n: f for n, f in cases.items() if not sys.argv[1:] or n in sys.argv[1:]}
    failed = []

    def run(name, f):
        start = time.time()
        try:
            f()
            print(f"ok    {name} ({time.time() - start:.1f}s)", flush=True)
        except Exception as e:
            failed.append(name)
            print(f"FAIL  {name}: {type(e).__name__}: {str(e)[:600]}", flush=True)

    with tempfile.TemporaryDirectory(prefix="restate-blood-e2e-") as tmp:
        tmp = TMP = pathlib.Path(tmp)
        server = start_server(tmp)
        sdk = None
        try:
            sdk = start_sdk(SDK)
            eventually(lambda: http(ADMIN, "health", method="GET")[0] == 200)
            status, got = http(ADMIN, "deployments", {"uri": f"http://127.0.0.1:{SDK}"})
            assert status == 201, got
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(lambda c: run(*c), [c for c in cases.items() if c[0] != "concurrency"]))
            if "concurrency" in cases:
                run("concurrency", cases["concurrency"])
            if not sys.argv[1:]:
                run("restart after SIGTERM", lambda: restart_case(signal.SIGTERM))
                run("restart after SIGKILL", lambda: restart_case(signal.SIGKILL))
        finally:
            if sdk and sdk.poll() is None:
                sdk.kill()
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()
            if failed:
                lines = (tmp / "server.log").read_text().splitlines()
                print("\n".join(re.sub(r"\x1b\[[0-9;]*m", "", l) for l in lines if "WARN" in l or "ERROR" in l)[-3000:])
    print(f"{len(failed)} failed" if failed else "all passed")
    sys.exit(bool(failed))


main()
