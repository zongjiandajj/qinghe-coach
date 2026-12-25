"""Always isolate normal pytest runs, even if the demo or a key is already active."""

import os, tempfile


def pytest_configure(config):
    folder = tempfile.TemporaryDirectory(prefix="test-coach-")
    os.environ["COACH_HOME"] = folder.name
    if os.environ.get("COACH_EVAL_LIVE") != "1":
        os.environ.pop("DASHSCOPE_API_KEY", None)
    config.add_cleanup(folder.cleanup)
