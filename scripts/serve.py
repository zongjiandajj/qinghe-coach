"""One launcher, a local web service and a separately supervised queue consumer."""

import signal
import fcntl, os, sys, threading, webbrowser, subprocess, socket
import uvicorn
from app.db.core import HOME, ROOT, cluster, migrate, seed
from app.main import app


def main():
    port = int(os.getenv("COACH_PORT", "8769"))
    url = f"http://127.0.0.1:{port}/"
    if "--showcase" in sys.argv:
        url += "#showcase"
    lock = (HOME / "web.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if "--open" in sys.argv:
            webbrowser.open(url)
        return
    bind = (
        "0.0.0.0"
        if os.getenv("COACH_CONTAINER") == "1" and os.getenv("COACH_SHOWCASE") == "1"
        else "127.0.0.1"
    )
    # Browser tests hold their loopback port across the process handoff.
    descriptor = os.environ.pop("COACH_TEST_LISTENER", None)
    if descriptor is None:
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((bind, port))
    else:
        sock = socket.socket(fileno=int(descriptor))
        sock.set_inheritable(False)
        if bind != "127.0.0.1" or sock.getsockname() != (bind, port):
            sock.close()
            raise RuntimeError("Unexpected browser test listener")
    cluster()
    migrate()
    seed()
    stop = HOME / "stop.request"
    stop.unlink(missing_ok=True)
    end = threading.Event()

    def worker():
        while not end.is_set():
            with subprocess.Popen(
                [sys.executable, "-B", "-m", "app.worker"], cwd=ROOT
            ) as sub:
                while not end.wait(0.4) and sub.poll() is None:
                    if stop.exists():
                        server.should_exit = True
                        break
                if sub.poll() is None:
                    sub.terminate()
                try:
                    sub.wait(5)
                except subprocess.TimeoutExpired:
                    sub.kill()
            end.wait(0.6)

    thread = threading.Thread(target=worker, daemon=True)
    server = uvicorn.Server(
        uvicorn.Config(
            app, host="127.0.0.1", port=port, access_log=False, proxy_headers=False
        )
    )
    if "--open" in sys.argv:
        threading.Timer(1, webbrowser.open, args=(url,)).start()
    print("客服陪练已启动", url, flush=True)

    # Uvicorn restores and replays SIGTERM after shutdown. Keep Python alive
    # for that replay so the worker and its private cluster can be reaped.
    def terminate(signum, frame):
        server.should_exit = True

    previous = signal.signal(signal.SIGTERM, terminate)
    thread.start()
    try:
        server.run(sockets=[sock])
    finally:
        end.set()
        thread.join(8)
        cluster(False)
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    main()
