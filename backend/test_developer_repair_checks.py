"""Local, offline regressions for website repair and final verification."""
import json
import subprocess
from unittest.mock import Mock, patch

import pytest

from modules.agents.coding import DeveloperAgent, DevTaskContract


@pytest.fixture
def agent():
    with patch("modules.agents.coding.get_coding_db", return_value=Mock()):
        worker = DeveloperAgent()
    worker._db.find_known_fix.return_value = None
    worker._db.get_evidence.return_value = []
    worker._llm.complete = Mock(return_value=None)
    worker._discovery.discover = Mock(return_value={"language": "node"})
    worker._repo_insp.inspect = Mock(return_value={})
    worker._map_architecture = Mock(return_value={})
    return worker


@pytest.mark.parametrize("module_type,script", [("commonjs", "build.js"), ("module", "scripts/build.js")])
def test_path_with_spaces_keeps_real_syntax_check(tmp_path, agent, module_type, script):
    root = tmp_path / "My coffee site"
    root.mkdir()
    (root / "package.json").write_text(json.dumps({"type": module_type}))
    app = root / "app.js"
    app.write_text("const app = 123")
    build = root / script
    build.parent.mkdir(exist_ok=True)
    load = ("const { execSync } = require('node:child_process');" if module_type == "commonjs"
            else "import { execSync } from 'node:child_process';")
    build.write_text(load + "\nconst file = process.cwd() + '/app.js';\n"
                     "execSync(\x60node --check \x24{file}\x60, { stdio: 'pipe' });\n")

    def run(*args, **kwargs):
        p = subprocess.run(["node", script], cwd=root, capture_output=True, text=True, timeout=10)
        return {"command": f"node {script}", "success": p.returncode == 0, "returncode": p.returncode,
                "stdout": p.stdout, "stderr": p.stderr}

    agent._build_runner.run_build = run
    first = run()
    assert not first["success"] and "Cannot find module" in first["stderr"]
    result = agent._debug_loop(DevTaskContract(task_id="site", workspace=str(root)), {}, {}, first,
                               "site", str(root), check_kind="build")
    assert result["resolved"] and result["last_check"]["success"]
    assert "--check" in build.read_text()
    agent._llm.complete.assert_not_called()
    app.write_text("const app = ;")
    bad = run()
    assert not bad["success"] and "SyntaxError" in bad["stderr"]


def test_read_only_context_constrained_to_local_stack_and_imports(tmp_path, agent):
    root = tmp_path / "site folder"
    src = root / "src"
    src.mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "build.js").write_text("root build")
    (root / "scripts/build.js").write_text("nested build")
    (src / "main.js").write_text("document.getElementById('pay').addEventListener('click', pay);")
    (root / "index.html").write_text("<button id='pay'>")
    (tmp_path / "outside.js").write_text("private data")
    (src / "cart.js").write_text("import './helpers.js'; import '../../outside.js';")
    (src / "helpers.js").write_text("export const total = 0")
    (src / "prices.js").write_text("const prices = [];")
    failure = {"command": "node --test", "stderr":
               f"TypeError: Cannot read properties of null (reading 'addEventListener')\n"
               f"    at render ({(src / 'cart.js').as_uri()}:12:16)\n"
               f"    at {src / 'prices.js'}:5:3\n"
               f"    at invalid ({tmp_path / 'outside.js'}:3:3)"}
    agent._debug_loop(DevTaskContract(task_id="site", workspace=str(root)), {}, {}, failure, "site", str(root))
    prompt = agent._llm.complete.call_args.args[1]
    for text in ("root build", "nested build", "document.getElementById", "button id",
                 "import './helpers.js'", "export const total", "const prices"):
        assert text in prompt
    assert "private data" not in prompt


@pytest.mark.parametrize("first_pass,final_pass", [(False, True), (True, False)])
def test_build_repair_verdict_uses_latest_test(tmp_path, agent, first_pass, final_pass):
    def check(success):
        return {"success": success, "returncode": int(not success), "passed": int(success),
                "failed": int(not success), "errors": 0, "skipped": 0, "stdout": "",
                "stderr": "" if success else "TypeError: Cannot read properties of null (reading 'addEventListener')"}
    agent._test_runner.run_tests = Mock(side_effect=[check(first_pass), check(final_pass)])
    agent._build_runner.run_build = Mock(side_effect=[check(False), check(True)])
    agent._debug_loop = Mock(side_effect=lambda *a, **kw: {"resolved": kw.get("check_kind") == "build"})
    result = agent.execute_contract(DevTaskContract(
        task_id="site", workspace=str(tmp_path), objective="Build website", task_type="build",
        current_state={"test_command": "node --test", "build_command": "node build.js"}))
    assert result.to_dict()["success"] is final_pass
    assert result.tests_run[-1]["success"] is final_pass
    if final_pass:
        assert not result.failures and not result.error
    else:
        assert "TypeError" in result.error and "addEventListener" in result.error
        assert agent._db.complete_task.call_args.kwargs["error"] == result.error

