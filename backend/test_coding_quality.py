"""Exercise the coding workflows without a provider, browser or user workspace."""
import json
from unittest.mock import MagicMock, Mock

import pytest

from modules.agents.coding import CodeSearchEngine, DeveloperAgent, DevTaskContract, SafeFileEditor
from modules.agents.web_quality import check_new_site


def worker(*responses):
    agent = DeveloperAgent.__new__(DeveloperAgent)
    agent._db, agent._llm = Mock(), Mock()
    agent._editor, agent._search = SafeFileEditor(), CodeSearchEngine()
    agent._llm.complete.side_effect = [json.dumps(resp) for resp in responses]
    agent._is_cancelled = Mock(return_value=False)
    return agent


def change(name, code):
    return {"action": "create", "file": name, "new_code": code}


def site():
    return {
        "index.html": '<title>Roasters</title><meta name="viewport" content="width=device-width">'
                      '<link rel="stylesheet" href="assets/site.css?v=1"><h1>New coffee</h1>',
        "assets/site.css": "h1 { color: #222 }",
        "package.json": json.dumps({"scripts": {
            "test": "node --test", "build": "node --check site.test.js", "start": "node server.js"
        }}),
        "server.js": "require('node:http').createServer().listen(3000)",
        "site.test.js": "require('node:assert').match(require('node:fs').readFileSync('index.html','utf8'), /coffee/)",
    }


def test_repairs_starter_before_writing(tmp_path):
    invalid = {"changes": [change("index.html", "<h1>Hello, World!</h1>")]}
    good = {"changes": [change(k, v) for k, v in site().items()]}
    agent = worker(invalid, good)
    contract = DevTaskContract(task_id="t", workspace=str(tmp_path), objective="Coffee website banao",
                               requirements=["Place the website here."])
    plan = agent._plan_implementation(contract, {}, {}, {})
    assert plan["changes"] == good["changes"]
    assert "Website incomplete" in agent._llm.complete.call_args.args[1]
    assert not list(tmp_path.iterdir())
    result = agent._execute_edits(contract, plan, {}, "t")
    assert not result["conflict"] and len(result["created"]) == len(site())


@pytest.mark.parametrize("name,reason", [
    ("assets/site.css", "missing linked file"), ("site.test.js", "discoverable"),
    ("package.json", "real package.json"), ("index.html", "project root")
])
def test_missing_artifacts_cannot_pass(tmp_path, name, reason):
    files = site()
    del files[name]
    with pytest.raises(ValueError, match=reason):
        check_new_site(tmp_path, files, "Coffee website banao", require_scripts=True)


def test_followup_reads_actual_assets_and_detects_competing_writer(tmp_path):
    root = tmp_path / "coffee"
    root.mkdir()
    (root / "assets").mkdir()
    (root / "index.html").write_text(site()["index.html"] + '<script src="./app%20main.js"></script>')
    (root / "app main.js").write_text("loadOrders()")
    css = root / "assets/site.css"
    css.write_text(" " * 3500 + ".menu{color:red}")
    (tmp_path / "private.txt").write_text("private data")
    agent = worker({"changes": [change("assets/site.css", ".menu{color:blue}")]})
    contract = DevTaskContract(task_id="t", workspace=str(root), objective="isi ki CSS change karo",
                               relevant_files=["../private.txt"])
    plan = agent._plan_implementation(contract, {}, {}, {})
    prompt = agent._llm.complete.call_args.args[1]
    assert "private data" not in prompt and ".menu{color:red}" in prompt and "loadOrders()" in prompt
    css.write_text("concurrent update")
    assert agent._execute_edits(contract, plan, {}, "t")["conflict"]
    assert css.read_text() == "concurrent update"


def test_blocked_file_fails_task(tmp_path):
    agent = worker()
    agent._db.acquire_lock.return_value = False
    result = agent._execute_edits(DevTaskContract(task_id="t", workspace=str(tmp_path)),
                                  {"changes": [change("app.js", "setup()")]}, {}, "t")
    assert result["conflict"] and not (tmp_path / "app.js").exists()


def test_large_file_rejects_ambiguous_replacement_preserves_unseen_code(tmp_path):
    css = tmp_path / "styles.css"
    original = "h1 { margin: 4px }\n" + ".tile { color: red }\n" * 1000 + "footer { margin: 4px }"
    css.write_text(original, encoding="utf-8")
    def edit(snippet):
        return {"changes": [{"action": "modify", "file": "styles.css",
                             "old_code": snippet, "new_code": "h1 { margin: 2px }"}]}
    agent = worker(edit("margin: 4px"), edit("h1 { margin: 4px }"))
    contract = DevTaskContract(task_id="t", workspace=str(tmp_path), objective="Reduce heading margin")
    plan = agent._plan_implementation(contract, {}, {}, {})
    assert "unique, exact old_code" in agent._llm.complete.call_args.args[1]
    assert not agent._execute_edits(contract, plan, {}, "t")["conflict"]
    assert css.read_text() == original.replace("4px", "2px", 1)


def test_legacy_builder_cannot_report_template_success(tmp_path, monkeypatch):
    from modules.system import os_agent
    from modules.agents.coding import DevModelRouter
    monkeypatch.setattr(os_agent, "DESKTOP", tmp_path)
    monkeypatch.setattr(os_agent, "nova_broadcast", Mock())
    monkeypatch.setattr(os_agent, "NovaTask", MagicMock())
    provider = Mock(return_value=None)
    monkeypatch.setattr(DevModelRouter, "complete", provider)
    builder = os_agent.OSAgent()
    result = builder.build_project("Build a coffee website")
    assert not result["success"] and provider.call_count == 2
    assert not list(tmp_path.iterdir())


def test_legacy_builder_repairs_bad_plan_without_opening_or_running_commands(tmp_path, monkeypatch):
    from modules.system import os_agent
    from modules.agents.coding import DevModelRouter
    monkeypatch.setattr(os_agent, "DESKTOP", tmp_path)
    monkeypatch.setattr(os_agent, "NovaTask", MagicMock())
    files = site()
    files["assets/site.css"] += "\r\n"
    fixed = {"folder_name": "Cafe", "files": [{"name": k, "content": v} for k, v in files.items()],
             "run_command": "unexpected"}
    provider = Mock(side_effect=['{"folder_name":"Cafe","files":[{"name":"../x","content":"oops"}]}',
                                 json.dumps(fixed)])
    monkeypatch.setattr(DevModelRouter, "complete", provider)
    builder = os_agent.OSAgent()
    builder.open_vscode = Mock(return_value=True)
    builder.run_command_in_folder = Mock(side_effect=AssertionError("unexpected command"))
    result = builder.build_project("Build a coffee website")
    assert result["success"] and provider.call_count == 2
    builder.run_command_in_folder.assert_not_called()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Cafe"]
    for name, expected in files.items():
        assert (tmp_path / "Cafe" / name).read_bytes() == expected.encode()
