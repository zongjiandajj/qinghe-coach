"""Keep the interview walkthrough connected to real code and tracked examples."""

import ast
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")


def test_local_document_links_and_python_examples():
    errors = []
    sources = {}
    for doc in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        for label, href in LINK.findall(doc.read_text()):
            location = urlsplit(href)
            if location.scheme or location.netloc or not location.path:
                continue
            path = (doc.parent / unquote(location.path)).resolve()
            context = f"{doc.relative_to(ROOT)} → {href}"
            if not path.is_relative_to(ROOT) or not path.exists():
                errors.append(f"{context} 文件缺失")
                continue
            line = re.fullmatch(r"L([0-9]+)", location.fragment)
            if not line or path.suffix != ".py":
                continue
            if path not in sources:
                code = path.read_text()
                names = {
                    node.lineno: node.name
                    for node in ast.walk(ast.parse(code))
                    if isinstance(
                        node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                    )
                }
                sources[path] = code.splitlines(), names
            lines, names = sources[path]
            n = int(line[1])
            if not 1 <= n <= len(lines) or not lines[n - 1].strip():
                errors.append(f"{context} 行号无效")
            symbol = re.search(r"`([a-zA-Z_]\w*)`$", label)
            if symbol and names.get(n) != symbol[1]:
                actual = next((k for k, v in names.items() if v == symbol[1]), None)
                errors.append(f"{context} 应指向 {symbol[1]}，当前定义在 {actual}")
    assert not errors, "\n".join(errors)


def test_native_ci_keeps_postgres_and_all_offline_checks():
    import yaml

    config = yaml.load(
        (ROOT / ".github/workflows/ci.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert {"push", "pull_request", "workflow_dispatch"} <= set(config["on"])
    native = config["jobs"]["offline"]
    assert "ubuntu-" in native["runs-on"] and "macos-" in native["runs-on"]
    assert "continue-on-error" not in native
    commands = [step.get("run", "") for step in native["steps"]]
    assert "python -m scripts.test_all -rs" in commands
    assert "python -m scripts.showcase --check" in commands
    assert "python -m scripts.regression" in commands
    assert any("pgserver" in cmd and "pg_ctl" in cmd for cmd in commands)
    assert any(
        step.get("run") == "scripts/test-container.sh"
        for step in config["jobs"]["container"]["steps"]
    )
