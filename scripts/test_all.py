import os, tempfile, subprocess, sys

with tempfile.TemporaryDirectory(prefix="test-") as folder:
    env = dict(os.environ, COACH_HOME=folder, PYTHONDONTWRITEBYTECODE="1")
    env.pop("DASHSCOPE_API_KEY", None)
    sys.exit(
        subprocess.call(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "tests",
                *sys.argv[1:],
            ],
            env=env,
        )
    )
