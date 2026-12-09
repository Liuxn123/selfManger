"""Concise project prompt and workflow conventions (2026-12-v2)."""
from __future__ import annotations

CONVENTION_VERSION = "2026-12-v2"
CODE_DIRECTORY = "code"
CODE_PROJECT_GUIDANCE = (
    f"代码、测试、脚本、依赖与运行环境统一放在 `{CODE_DIRECTORY}/`（Python 虚拟环境用 `{CODE_DIRECTORY}/.venv`），"
    f"安装依赖和运行测试以 `{CODE_DIRECTORY}/` 为工作目录；接手已有工程时沿用既有结构。"
)

MAIN_PROMPT = """请接手项目「{{NAME}}」（{{ID}}），目录：{{PATH}}。
先读根目录 `AGENTS.md`（规则、命令与边界）和 `PLAN.md`（当前阶段、里程碑与任务），按需读 `PROGRESS.md` 末尾。
若 `PLAN.md` 的规划状态为「草案」，请先按 `project-workflow` 技能与我确认规划摘要再实施；若已确认且未指定本轮需求，按 `PLAN.md` 顺序推进首项未完成任务。

本轮需求：
（留空则按 PLAN.md 推进）
"""

REVIEW_SHORTCUT = """按 `project-workflow` 技能执行「项目盘点与重规划」：
对照 `PLAN.md` 与项目实际代码/运行结果，列出差距与调整后的规划摘要请我确认；确认前不修改业务代码。
"""

ACCEPTANCE_SHORTCUT = """按 `project-workflow` 技能执行「阶段验收」：验收里程碑 {{里程碑编号}}。
逐项核对 `PLAN.md` 中的验收条件与实际证据，输出结论并追加至 `PROGRESS.md`；验收期间不修改业务代码。
"""

AGENT_WORKFLOW = """## Boundaries

- **Always**：先读现有代码，只改本轮范围；改动后按风险验证；任务与进度维护在 `PLAN.md`，实质进展与证据追加到 `PROGRESS.md`。
- **Ask First**：`PLAN.md` 规划状态为「草案」时，先展示摘要并获用户明确同意后再实施；涉及目标、范围、数据结构变更或新增外部依赖前先确认。
- **Never**：未经明确授权不自动提交、推送或发布；不读写凭据；不覆盖用户原文，不手工修改 `任务/项目任务.md` 快照。
"""

TASK_FORMAT = """## Planning & Tasks

- Agent 执行任务与阶段目标统一维护在 `PLAN.md`；`PROGRESS.md` 只追加事实与验证证据。
- 应用业务任务以 selfManger 的 SQLite 为准；`任务/项目任务.md` 为单向只读快照。
"""


def project_prompt(name: str, identity: str, directory: str, request="", references=()) -> str:
    text = MAIN_PROMPT
    for key, value in {"NAME": name, "ID": identity, "PATH": directory}.items():
        text = text.replace("{{" + key + "}}", value)
    if references:
        ref_block = "\n本轮额外参考文件：\n" + "".join(f"- {path}\n" for path in references) + "\n"
        text = text.replace("\n本轮需求：", ref_block + "本轮需求：", 1)
    if request.strip():
        text = text[:text.rindex("本轮需求：")] + "本轮需求：\n" + request.strip() + "\n"
    return text


def prompt_document() -> str:
    return (
        "# {{NAME}} AI 提示词\n\n"
        "```text\n" + project_prompt("{{NAME}}", "{{ID}}", "{{PATH}}") + "```\n\n"
        "## 常用快捷指令\n\n"
        "### 项目盘点与重规划\n\n```text\n" + REVIEW_SHORTCUT + "```\n\n"
        "### 阶段验收\n\n```text\n" + ACCEPTANCE_SHORTCUT + "```\n"
    )
