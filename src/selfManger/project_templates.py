"""Minimal Agent-native project templates (2026-12-v2): AGENTS.md + CLAUDE.md + PLAN.md + PROGRESS.md + Skill."""
from __future__ import annotations

BUILTIN_WORKFLOW_SKILL_NAME = "project-workflow"

BUILTIN_WORKFLOW_SKILL = """---
name: project-workflow
description: On-demand project planning alignment, re-planning review, and milestone acceptance workflows for this repository.
---

# Project Workflow Skill

只在以下三种场景按需加载本技能，日常开发直接遵循根目录 `AGENTS.md` 即可。

## 1. 新项目规划对齐（当 `PLAN.md` 规划状态为「草案」时）

1. 阅读 `AGENTS.md` 与 `PLAN.md` 中的目标，区分「用户明确要求」「已核实事实」「待确认假设」。
2. 能从现有文件核实的自行核实；只向用户提出影响方向的关键问题。
3. 输出精炼规划摘要并请用户明确确认：目标、范围与不做事项、核心里程碑及验收条件、近期前 3 项任务、待确认假设。
4. 仅当用户明确同意（如“确认”“就这样”）后：
   - 补全 `AGENTS.md` 中的 Commands / Architecture；
   - 更新 `PLAN.md`（规划状态改为 `已确认`，写明确认日期，补全里程碑与任务，将 `T-001` 标为完成）。
5. 未获确认前不修改业务代码。

## 2. 项目盘点与重规划

1. 对照 `PLAN.md` 与项目实际代码、文档和运行结果，列出差距（已完成未记录、已记录未完成、目标或范围变化）。
2. 给出调整后的规划摘要请用户确认；确认前不修改业务代码。
3. 确认后更新 `PLAN.md`，保留已完成任务记录，并将盘点结论追加到 `PROGRESS.md`。

## 3. 阶段验收

1. 逐项对照 `PLAN.md` 中目标里程碑的验收条件，检查真实证据（文件、测试命令输出、运行结果）。
2. 输出每项条件的结论、证据与缺口，将验收记录追加至 `PROGRESS.md`。
3. 里程碑改为「已验收」须经用户明确同意；验收期间不修改业务代码。
"""

DOCUMENT_BODIES = {
    "AGENTS.md": """# {{ID}} — {{NAME}}

> 约定版本：2026-12-v2 · 路径：`{{PATH}}` · Obsidian：`{{VAULT}}`

## Project

- **目标**：{{GOAL}}
- **类型 / 技术栈**：{{PROJECT_TYPE}} / {{TECHNOLOGY_STACK}}

## Commands

- Install: `待补`
- Run: `待补`
- Test: `待补`
- Lint / Typecheck: `待补`

## Architecture

- **目录**：{{DIRECTORY_DESCRIPTION}}
- **核心文件**：`AGENTS.md`（规则与命令）、`PLAN.md`（阶段、里程碑与任务）、`PROGRESS.md`（进展与验证证据）。
- **按需工作流**：规划对齐、项目盘点与阶段验收见内置技能 `project-workflow`（`.agents/skills/project-workflow/SKILL.md`）。

## Boundaries

- **Always**：先读现有代码，只改本轮范围；改动后按风险验证；任务与进度维护在 `PLAN.md`，实质改动与证据追加到 `PROGRESS.md`。
- **Ask First**：`PLAN.md` 规划状态为「草案」时先与用户确认规划摘要再实施；变更目标、范围、数据结构或新增依赖前先确认。
- **Never**：未经明确授权不自动提交、推送或发布；不读写凭据；不覆盖用户原文，不修改 `任务/项目任务.md` 快照。

## Gotchas

- （暂无；只记录已验证的长期决策与踩坑经验）
""",
    "CLAUDE.md": """# {{NAME}}

@AGENTS.md
@PLAN.md
""",
    "PLAN.md": """# {{NAME}} 计划

- **当前阶段**：刚创建
- **规划状态**：草案
- **阻塞**：无

## 里程碑

| 编号 | 阶段成果 | 验收条件 | 目标日期 | 状态 | 验收证据 |
|---|---|---|---|---|---|

## 任务

- [ ] `T-001` 核对目标、范围和验收条件，按 `project-workflow` 技能与用户确认规划后更新本文件
""",
    "PROGRESS.md": """# {{NAME}} 进展记录

> 只追加当轮实际改动、验证证据与未完成项；新会话按需只读末尾。

## {{DATE}} — 项目初始化

- 创建目录：{{CREATED_DIRECTORIES}}
- 初始文件：`AGENTS.md`、`CLAUDE.md`、`PLAN.md`、`PROGRESS.md`、内置技能 `project-workflow`
- 复制 Skills：{{COPIED_SKILLS}}
- 待办：按 `PLAN.md` 的 `T-001` 核对目标并确认规划
""",
    # Legacy templates retained only for on-demand backward compatibility with pre-v2 projects.
    "MILESTONES.md": """# 里程碑

| 编号 | 阶段成果 | 验收条件 | 目标日期 | 状态 | 验收证据 |
|---|---|---|---|---|---|
""",
    "PROJECT.md": """# 项目背景

- 项目名称：{{NAME}}
- 项目编号：{{ID}}
- 项目路径：{{PATH}}
- 项目类型：{{PROJECT_TYPE}}
- 技术栈：{{TECHNOLOGY_STACK}}
- 创建日期：{{DATE}}

## 项目目标

{{GOAL}}
""",
    "MEMORY.md": """# 长期记忆

（暂无）
""",
}
