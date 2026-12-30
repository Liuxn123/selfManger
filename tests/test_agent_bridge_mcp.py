from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path

from tests.support import TestDirectory

from selfManger.action_center import ActionCenter
from selfManger.agent_bridge import AgentBridge
from selfManger.cli import run_cli
from selfManger.domain import UserError
from selfManger.mcp_server import MCPServer
from selfManger.project_workspaces import ProjectWorkspace
from selfManger.runtime import TaskContext
from selfManger.storage import Store
from selfManger.workbench import frontmatter


class AgentBridgeAndMCPTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TestDirectory()
        self.root = Path(self.temporary.name)
        self.data_dir = self.root / "data"
        self.workspace_root = self.root / "workspace"
        self.store = Store(self.data_dir)
        self.workspace = ProjectWorkspace(self.workspace_root)
        self.context = TaskContext()
        self.workspace.initialize(self.context)
        self.store.set_setting("project_workspace", str(self.workspace.root))
        self.created = self.workspace.create("演示项目", "验证本地 Agent 桥接", False, self.context)
        self.project_id = self.created["project_id"]
        self.bridge = AgentBridge(self.store)

    def tearDown(self):
        self.temporary.cleanup()

    def test_bridge_end_to_end_actions_projects_tasks_and_reviews(self):
        today = date.today().isoformat()
        plan = ActionCenter(self.store).save_plan({
            "title": "季度能力升级",
            "status": "active",
            "due_date": today,
            "project_id": self.project_id,
            "project_root": str(self.workspace.root),
        })

        created_action = self.bridge.create_action(
            "整理今日优先项",
            due_date=today,
            priority="high",
            project_id=self.project_id,
            plan_id=plan["id"],
            notes="来自外部 Agent",
        )["action"]
        created_task = self.bridge.create_project_task(
            self.project_id,
            "实现 MCP 工具层",
            due_date=today,
            priority="high",
            status="active",
        )
        task_id = created_task["task"]["id"]
        self.assertEqual(created_task["backup"]["state"], "current")

        snapshot_file = Path(self.created["directory"]) / "任务" / "项目任务.md"
        self.assertTrue(snapshot_file.is_file())
        self.assertIn("实现 MCP 工具层", snapshot_file.read_text(encoding="utf-8"))

        today_view = self.bridge.list_today_actions(day=today)
        self.assertEqual(today_view["total"], 2)
        self.assertEqual(today_view["pending"], 2)
        ids = {row["id"] for row in today_view["actions"]}
        self.assertEqual(ids, {created_action["id"], task_id})

        updated = self.bridge.set_task_status(task_id, "done")
        self.assertEqual(updated["task"]["status"], "done")
        self.assertEqual(updated["backup"]["state"], "current")

        open_today = self.bridge.list_today_actions(day=today, include_done=False)
        self.assertEqual(open_today["done"], 1)
        self.assertEqual(open_today["pending"], 1)
        self.assertEqual([row["id"] for row in open_today["actions"]], [created_action["id"]])

        plans = self.bridge.list_plans(status="active")
        self.assertEqual(plans["count"], 1)
        self.assertEqual(plans["plans"][0]["id"], plan["id"])

        projects = self.bridge.list_projects()
        self.assertEqual(projects["count"], 1)
        self.assertTrue(projects["projects"][0]["is_v2"])

        overview = self.bridge.get_project_overview(self.project_id)
        self.assertEqual(overview["id"], self.project_id)
        self.assertEqual(overview["task_counts"]["total"], 2)
        self.assertEqual(overview["task_counts"]["done"], 1)

        task_list = self.bridge.list_project_tasks(self.project_id, status="done")
        self.assertEqual(task_list["count"], 1)
        self.assertEqual(task_list["tasks"][0]["id"], task_id)

        rev1 = self.bridge.save_review_draft("weekly", "本周复盘", "## 完成\n- 完成桥接", day=today)
        self.assertFalse(rev1["updated_existing"])
        rev2 = self.bridge.save_review_draft("weekly", "本周复盘（更新）", "## 完成\n- 完成桥接与测试", day=today)
        self.assertTrue(rev2["updated_existing"])
        self.assertEqual(rev1["review"]["id"], rev2["review"]["id"])
        self.assertEqual(rev2["review"]["title"], "本周复盘（更新）")

    def test_archived_project_hidden_by_default_and_blocks_new_tasks(self):
        self.workspace.set_archived(self.project_id, True, self.context)
        self.assertEqual(self.bridge.list_projects()["count"], 0)
        self.assertEqual(self.bridge.list_projects(include_archived=True)["count"], 1)
        with self.assertRaises(UserError):
            self.bridge.create_project_task(self.project_id, "不应写入已归档项目")

    def test_cli_json_and_human_outputs_and_error_handling(self):
        out, err = io.StringIO(), io.StringIO()
        code = run_cli(
            ["--data-dir", str(self.data_dir), "--json", "add-task", self.project_id, "CLI 新增任务"],
            stdout=out,
            stderr=err,
        )
        self.assertEqual(code, 0, err.getvalue())
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["task"]["title"], "CLI 新增任务")

        out2, err2 = io.StringIO(), io.StringIO()
        code2 = run_cli(
            ["--data-dir", str(self.data_dir), "projects"],
            stdout=out2,
            stderr=err2,
        )
        self.assertEqual(code2, 0, err2.getvalue())
        self.assertIn(self.project_id, out2.getvalue())

        out3, err3 = io.StringIO(), io.StringIO()
        code3 = run_cli(
            ["--data-dir", str(self.data_dir), "--json", "project", "P-9999-999"],
            stdout=out3,
            stderr=err3,
        )
        self.assertEqual(code3, 2)
        self.assertIn("未在当前工作区找到项目", json.loads(err3.getvalue())["error"])

    def test_mcp_server_ndjson_and_content_length_protocols(self):
        server = MCPServer(self.bridge)
        init_resp = server.handle_message({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        })
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "selfManger")
        self.assertIsNone(server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))

        tools_resp = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {tool["name"] for tool in tools_resp["result"]["tools"]}
        self.assertIn("list_today_actions", tool_names)
        self.assertIn("create_project_task", tool_names)
        self.assertIn("save_review_draft", tool_names)

        bad_resp = server.handle_message({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_project_overview", "arguments": {"project_id": "P-NOPE"}},
        })
        self.assertTrue(bad_resp["result"]["isError"])

        # Content-Length framing round-trip
        req_bytes = json.dumps({"jsonrpc": "2.0", "id": 4, "method": "ping"}).encode("utf-8")
        framed_in = io.BytesIO(f"Content-Length: {len(req_bytes)}\r\n\r\n".encode("ascii") + req_bytes)
        framed_out = io.BytesIO()
        self.assertEqual(server.serve_stdio(framed_in, framed_out), 0)
        raw_out = framed_out.getvalue().decode("utf-8")
        self.assertTrue(raw_out.startswith("Content-Length: "))
        self.assertIn('"result": {}', raw_out)

    def test_mcp_subprocess_stdio_roundtrip(self):
        src_root = Path(__file__).resolve().parents[1] / "src"
        env = {**os.environ, "PYTHONPATH": str(src_root)}
        requests = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "create_action",
                    "arguments": {"title": "MCP 子进程行动", "due_date": date.today().isoformat()},
                },
            }),
            json.dumps({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "list_today_actions", "arguments": {}},
            }),
        ]) + "\n"
        proc = subprocess.run(
            [sys.executable, "-m", "selfManger.mcp_server", "--data-dir", str(self.data_dir)],
            input=requests.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            timeout=20,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        responses = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines() if line.strip()]
        self.assertEqual([resp["id"] for resp in responses], [1, 2, 3])
        today_payload = json.loads(responses[2]["result"]["content"][0]["text"])
        self.assertEqual(today_payload["total"], 1)
        self.assertEqual(today_payload["actions"][0]["title"], "MCP 子进程行动")

    def test_v2_project_builtin_skill_contract_and_discovery(self):
        project_dir = Path(self.created["directory"])
        skill_file = project_dir / ".agents" / "skills" / "project-workflow" / "SKILL.md"
        self.assertTrue(skill_file.is_file())
        self.assertFalse((project_dir / ".claude").exists())
        self.assertFalse((project_dir / ".selfManger").exists())
        meta, body = frontmatter(skill_file.read_text(encoding="utf-8"))
        self.assertEqual(meta.get("name"), "project-workflow")
        self.assertTrue(str(meta.get("description") or "").strip())
        self.assertIn("新项目规划对齐", body)
        self.assertIn("项目盘点与重规划", body)
        self.assertIn("阶段验收", body)
        discovered = self.workspace.project_skills(self.project_id, self.context)
        self.assertTrue(any(item["name"] == "project-workflow" for item in discovered))


if __name__ == "__main__":
    unittest.main()
