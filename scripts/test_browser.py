"""Run against a fresh PG cluster, without reading an installed cloud key."""

import psutil
import os, tempfile, subprocess, sys, time, socket
from pathlib import Path
from urllib.request import urlopen
from urllib.error import URLError

root = Path(__file__).resolve().parents[1]
folder = root / ".browser-test"
folder.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix="test-ui-", dir=folder) as tmp:
    env = dict(
        os.environ, COACH_HOME=tmp, PYTHONDONTWRITEBYTECODE="1"
    )
    env.pop("DASHSCOPE_API_KEY", None)
    for name in ("MONITOR_URL", "COACH_CONTAINER", "COACH_SHOWCASE"):
        env.pop(name, None)
    module = (
        "scripts.showcase"
        if any(s in sys.argv for s in ("--cohorts", "--monitor"))
        else "scripts.serve"
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        env.update(COACH_PORT=str(port), COACH_TEST_LISTENER=str(sock.fileno()))
        p = subprocess.Popen(
            [sys.executable, "-m", module], cwd=root, env=env, pass_fds=(sock.fileno(),)
        )
    env.pop("COACH_TEST_LISTENER")
    try:
        for i in range(180):
            if p.poll() is not None:
                raise RuntimeError("Cannot start test service")
            try:
                with urlopen(f"http://127.0.0.1:{port}/", timeout=1) as r:
                    if r.status == 200:
                        break
            except URLError:
                time.sleep(0.25)
        else:
            raise RuntimeError("Startup timeout")
        subprocess.run(
            [
                "node",
                root
                / "tests/e2e"
                / (
                    "recovery.mjs"
                    if "--recovery" in sys.argv
                    else "release.mjs"
                    if "--release" in sys.argv
                    else "monitor.mjs"
                    if "--monitor" in sys.argv
                    else "cohorts.mjs"
                    if "--cohorts" in sys.argv
                    else "quality.mjs"
                    if "--quality" in sys.argv
                    else "tutor.mjs"
                    if "--tutor" in sys.argv
                    else "growth.mjs"
                    if "--growth" in sys.argv
                    else "walkthrough.mjs"
                ),
            ],
            env=env,
            cwd=folder,
            check=True,
        )
    finally:
        if p.poll() is None:
            children = psutil.Process(p.pid).children()
            p.terminate()
            exit_code = p.wait(15)
            _, survivors = psutil.wait_procs(children, timeout=3)
            if survivors or exit_code != 0:
                raise RuntimeError(
                    f"Shutdown failed: return code {exit_code}, {len(survivors)} children left"
                )
            print("PASS graceful shutdown")
        else:
            raise RuntimeError("Service stopped unexpectedly")
