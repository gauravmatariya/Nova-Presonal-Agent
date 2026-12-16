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


def test_nextjs_ecommerce_planner_checks_and_chunked_fallback(tmp_path):
    from modules.nova_goal_planner import NovaGoalPlanner, _extract_name
    brief = (
        "Build a professional, responsive e-commerce storefront using Next.js, TypeScript and Tailwind CSS. "
        "Include working product search, filters, product details, cart quantity controls and a demo checkout. "
        "Use realistic local demo data, no dead links or empty sections. Make the project ready for backend integration."
    )
    extracted = _extract_name(brief)
    assert extracted != "ready"
    graph = NovaGoalPlanner().plan(brief, workspace_override=str(tmp_path))
    dev_node = next(n for n in graph.nodes.values() if n.tool == "develop_project")
    assert dev_node.params["preferred_stack"] == "nextjs"
    verify_node = next(n for n in graph.nodes.values() if n.tool == "verify_path")
    assert verify_node.params["path"].endswith("package.json")

    next_files = {
        "package.json": json.dumps({"dependencies": {"next": "15.0.0"}, "scripts": {"build": "next build", "test": "node --test", "start": "next start"}}),
        "src/app/page.tsx": "export default function Home(){ return <main>Storefront</main> }",
        "src/app/globals.css": "body { margin: 0; }",
        "store.test.js": "require('node:assert').ok(true);",
    }
    check_new_site(tmp_path, next_files, brief, require_scripts=True)

    # Simulate timeout on single-shot followed by successful chunked manifest + files generation
    agent = DeveloperAgent.__new__(DeveloperAgent)
    agent._db, agent._llm = Mock(), Mock()
    agent._editor, agent._search = SafeFileEditor(), CodeSearchEngine()
    agent._is_cancelled = Mock(return_value=False)
    agent._llm.complete.side_effect = [
        None,
        None,
        json.dumps({
            "summary": "Manifest",
            "foundation_changes": [{"file": "package.json", "action": "create", "new_code": next_files["package.json"]}],
            "remaining_files": ["src/app/page.tsx", "src/app/globals.css", "store.test.js"],
        }),
        json.dumps({"changes": [
            change("src/app/page.tsx", next_files["src/app/page.tsx"]),
            change("src/app/globals.css", next_files["src/app/globals.css"]),
            change("store.test.js", next_files["store.test.js"]),
        ]}),
    ]
    contract = DevTaskContract(
        task_id="nxt",
        workspace=str(tmp_path),
        objective=brief,
        requirements=["Place the website here."],
        current_state={"preferred_stack": "nextjs"},
    )
    plan = agent._plan_implementation(contract, {}, {}, {})
    assert len(plan["changes"]) == 4


def test_hinglish_ecommerce_plan_keeps_static_stack_and_unicode_space_path(tmp_path):
    from modules.nova_goal_planner import NovaGoalPlanner
    unicode_ws = tmp_path / "मेरे प्रोजेक्ट Store"
    unicode_ws.mkdir()
    agent = DeveloperAgent()
    agent._db.create_task("u1", "g1", "mere liye e comarce website baano", "sub", str(unicode_ws), "auto", "LOW")
    files = site()
    plan_res = {"changes": [change(k, v) for k, v in files.items()], "summary": "Static store"}
    graph = NovaGoalPlanner().plan("mere liye e comarce website baano", workspace_override=str(unicode_ws))
    dev_node = next(n for n in graph.nodes.values() if n.tool == "develop_project")
    assert dev_node.params["preferred_stack"] == "static_html"
    contract = DevTaskContract(task_id="u1", workspace=str(unicode_ws), objective="mere liye e comarce website baano",
                               requirements=["Place the website here."], current_state={"preferred_stack": "static_html"})
    edit_res = agent._execute_edits(contract, plan_res, {}, "u1")
    assert not edit_res["conflict"]
    smoke = agent._verify_local_preview_smoke(str(unicode_ws), {"language": "node", "framework": "unknown"}, "u1")
    assert smoke["checked"] and smoke["success"]


def test_dependency_install_failure_invokes_debug_loop_and_recovers(tmp_path):
    agent = DeveloperAgent()
    agent._db.create_task("depfix", "g2", "Fix deps", "sub", str(tmp_path), "auto", "LOW")
    pkg = tmp_path / "package.json"
    pkg.write_text(json.dumps({"dependencies": {"nonexistent-pkg-xyz": "99.0.0"}, "scripts": {"test": "node --test", "build": "node -e 'process.exit(0)'"}}), encoding="utf-8")
    agent._run_install_check = Mock(side_effect=[
        {"success": False, "returncode": 1, "stdout": "", "stderr": "npm ERR! 404 Not Found - nonexistent-pkg-xyz", "command": "npm install --no-audit --no-fund"},
        {"success": True, "returncode": 0, "stdout": "added 1 package", "stderr": "", "command": "npm install --no-audit --no-fund"},
    ])
    agent._llm.complete = Mock(return_value=json.dumps({
        "hypothesis": "Removed broken nonexistent dependency",
        "root_cause": "404 Not Found in package.json",
        "fix": {"file": "package.json", "action": "modify", "new_code": json.dumps({"dependencies": {}, "scripts": {"test": "node --test", "build": "node -e 'process.exit(0)'"}}), "description": "fix deps"},
        "confidence": 0.9,
    }))
    contract = DevTaskContract(task_id="depfix", workspace=str(tmp_path), objective="Fix deps")
    res = Mock()
    res.failures = []
    res.recovery = []
    ok = agent._ensure_dependencies(contract, {}, {"language": "node"}, "depfix", str(tmp_path), res)
    assert ok is True
    assert not res.failures
    assert (tmp_path / ".nova_deps_hash").is_file()


def test_static_stack_enforces_zero_dep_and_chunked_fallback_handles_static(tmp_path):
    static_files = {
        "package.json": json.dumps({
            "dependencies": {},
            "scripts": {
                "build": "node -e \"require('fs').accessSync('index.html')\"",
                "test": "node --test",
                "start": "node server.mjs",
            },
        }),
        "index.html": "<title>Bazaar</title><meta name=\"viewport\" content=\"width=device-width\"><link rel=\"stylesheet\" href=\"styles.css\"><main>Shop</main><script src=\"app.js\"></script>",
        "styles.css": "body { font-family: sans-serif; }",
        "app.js": "console.log('ready');",
        "tests/site.test.mjs": "import test from 'node:test'; import assert from 'node:assert/strict'; test('ok', () => assert.ok(true));",
    }
    agent = worker(
        None,
        None,
        {
            "summary": "Static manifest",
            "foundation_changes": [
                {"file": "package.json", "action": "create", "new_code": static_files["package.json"]},
                {"file": "index.html", "action": "create", "new_code": static_files["index.html"]},
            ],
            "remaining_files": ["styles.css", "app.js", "tests/site.test.mjs"],
        },
        {
            "changes": [
                change("styles.css", static_files["styles.css"]),
                change("app.js", static_files["app.js"]),
                change("tests/site.test.mjs", static_files["tests/site.test.mjs"]),
            ]
        },
    )
    contract = DevTaskContract(
        task_id="stat1",
        workspace=str(tmp_path),
        objective="mere liye e comarce website baano",
        requirements=["Place the website here."],
        current_state={"preferred_stack": "static_html"},
    )
    plan = agent._plan_implementation(contract, {"language": "node"}, {}, {})
    first_prompt = agent._llm.complete.call_args_list[0].args[1]
    assert "ZERO external npm packages" in first_prompt
    assert len(plan["changes"]) == 5
    pkg_change = next(c for c in plan["changes"] if c["file"] == "package.json")
    assert json.loads(pkg_change["new_code"])["dependencies"] == {}


def test_inspect_forces_past_max_context_limit_on_large_nextjs_repo(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"next": "15.0.0"}, "scripts": {"build": "next build", "test": "node --test"}}), encoding="utf-8")
    comp_dir = tmp_path / "src" / "components"
    comp_dir.mkdir(parents=True)
    for i in range(50):
        (comp_dir / f"Tile{i:02d}.tsx").write_text(f"export function Tile{i:02d}() {{ return null; }}\n", encoding="utf-8")
    test_dir = tmp_path / "tests"
    test_dir.mkdir()
    (test_dir / "store.test.mjs").write_text("import assert from 'node:assert/strict';\nassert.ok(true);\n", encoding="utf-8")

    edit_plan = {"changes": [{"action": "modify", "file": "tests/store.test.mjs", "new_code": "import assert from 'node:assert/strict';\nassert.strictEqual(1, 1);\n"}]}
    agent = worker(edit_plan, edit_plan)
    contract = DevTaskContract(
        task_id="nxt-force",
        workspace=str(tmp_path),
        objective="Update store test assertion",
        current_state={"preferred_stack": "nextjs"},
    )
    plan = agent._plan_implementation(contract, {"language": "node", "framework": "nextjs"}, {}, {})
    assert "tests/store.test.mjs" in plan["files_to_read"]
    assert plan["changes"][0]["file"] == "tests/store.test.mjs"
    assert agent._llm.complete.call_count == 2


def test_static_stack_rejects_jsdom_and_npm_install_in_test_script(tmp_path):
    bad_static = {
        "package.json": json.dumps({
            "dependencies": {"jsdom": "^24.0.0"},
            "scripts": {"build": "node -e \"1\"", "test": "npm install && node --test", "start": "node server.mjs"},
        }),
        "index.html": "<title>Shop</title><meta name=\"viewport\" content=\"width=device-width\"><link rel=\"stylesheet\" href=\"styles.css\"><main>Shop</main>",
        "styles.css": "body{margin:0}",
        "tests/site.test.mjs": "import assert from 'node:assert/strict'; assert.ok(true);",
    }
    good_static = {
        **bad_static,
        "package.json": json.dumps({
            "dependencies": {},
            "scripts": {"build": "node -e \"require('fs').accessSync('index.html')\"", "test": "node --test", "start": "node server.mjs"},
        }),
    }
    agent = worker({"changes": [change(k, v) for k, v in bad_static.items()]}, {"changes": [change(k, v) for k, v in good_static.items()]})
    contract = DevTaskContract(
        task_id="stat-nojsdom",
        workspace=str(tmp_path),
        objective="mere liye e comarce website baano",
        requirements=["Place the website here."],
        current_state={"preferred_stack": "static_html"},
    )
    plan = agent._plan_implementation(contract, {"language": "node"}, {}, {})
    assert agent._llm.complete.call_count == 2
    assert "no jsdom" in agent._llm.complete.call_args_list[1].args[1]
    assert json.loads(next(c for c in plan["changes"] if c["file"] == "package.json")["new_code"])["dependencies"] == {}


def test_debug_loop_applies_multifile_changes_and_deletes_incompatible_test(tmp_path):
    agent = DeveloperAgent()
    agent._db.create_task("dbgmulti", "gm", "Fix tests", "sub", str(tmp_path), "auto", "LOW")
    bad_ts = tmp_path / "tests" / "bad.test.ts"
    bad_ts.parent.mkdir(parents=True)
    bad_ts.write_text("const el = <App />;", encoding="utf-8")

    agent._test_runner.run_tests = Mock(return_value={"success": True, "returncode": 0, "passed": 2, "failed": 0})
    agent._llm.complete = Mock(return_value=json.dumps({
        "hypothesis": "JSX inside .test.ts fails under node --test",
        "root_cause": "ERR_INVALID_TYPESCRIPT_SYNTAX",
        "changes": [
            {"file": "tests/bad.test.ts", "action": "delete"},
            {"file": "tests/store.test.mjs", "action": "create", "new_code": "import test from 'node:test';\nimport assert from 'node:assert/strict';\ntest('ok', () => assert.ok(true));\n"},
        ],
        "confidence": 0.92,
    }))
    contract = DevTaskContract(task_id="dbgmulti", workspace=str(tmp_path), objective="Fix Next.js tests", current_state={"preferred_stack": "nextjs"})
    out = agent._debug_loop(contract, {}, {"language": "node", "framework": "nextjs"}, {"command": "npm test", "returncode": 1, "stdout": "", "stderr": "ERR_INVALID_TYPESCRIPT_SYNTAX"}, "dbgmulti", str(tmp_path))
    assert out["resolved"] is True
    assert not bad_ts.exists()
    assert (tmp_path / "tests" / "store.test.mjs").is_file()


def test_managed_nextjs_uses_chunked_plan_first(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_MANAGED_AI", "1")
    pkg = json.dumps({"dependencies": {"next": "15.0.0"}, "scripts": {"build": "next build", "test": "node --test", "start": "next start"}})
    agent = worker(
        {
            "summary": "Manifest",
            "foundation_changes": [
                change("package.json", pkg),
                change("lib/store.mjs", "export const ITEMS = [{id:1,name:'Tee',price:10}];\n"),
            ],
            "remaining_files": ["src/app/page.tsx", "src/app/globals.css", "tests/store.test.mjs"],
        },
        {"changes": [
            change("src/app/page.tsx", "export default function Home(){ return <main>Shop</main>; }"),
            change("src/app/globals.css", "body { margin: 0; }"),
            change("tests/store.test.mjs", "import test from 'node:test'; import assert from 'node:assert/strict'; test('ok', () => assert.ok(true));"),
        ]},
    )
    contract = DevTaskContract(
        task_id="nxt-managed",
        workspace=str(tmp_path),
        objective="Build storefront with Next.js",
        requirements=["Place the website here."],
        current_state={"preferred_stack": "nextjs"},
    )
    plan = agent._plan_implementation(contract, {}, {}, {})
    assert agent._llm.complete.call_count == 2
    assert len(plan["changes"]) == 5
