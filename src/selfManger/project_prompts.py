"""Versioned project guidance shared by copy dialogs and generated files."""
from __future__ import annotations

CONVENTION_VERSION = "2026-11-v1"
CODE_DIRECTORY = "code"
CODE_PROJECT_GUIDANCE = (
    f"新建代码类项目时，在项目根目录下创建 `{CODE_DIRECTORY}/`，将源码、测试、脚本、"
    f"依赖配置和运行环境放在其中。创建 Python 虚拟环境时使用 `{CODE_DIRECTORY}/.venv`，"
    f"安装依赖和执行构建时以 `{CODE_DIRECTORY}/` 为工作目录。项目管理文档保留在项目根目录及 `agent/`。"
    "接手已有实现时，沿用已确认的工程结构，迁移需单独确认。"
)

MAIN_PROMPT = """请接手项目「{{NAME}}」（{{ID}}）。
项目真实目录：{{PATH}}。

1. 读取上下文
先遵守适用的 AGENTS.md，再读取 agent/README.md，
按其中的顺序读取项目背景、长期决策、当前状态、任务清单和近期交接。
业务资料按本轮需要读取。

2. 确定本轮行动
- 用户有明确需求时，以本轮需求为准，并遵守已有授权。
- 本轮需求为空时，执行 TASKS.md 中按清单顺序的第一项「可执行」任务
  （状态为待办或进行中，且无阻塞）。
- 没有可执行任务时，说明缺少什么，不自行扩展工作范围。

3. 按规划状态处理
以 STATUS.md 的「当前阶段」和「规划状态」为准，
不凭文件创建时间或自身判断认定项目刚创建、规划已经可用。
字段缺失或值不在规定取值内时，按「草案」处理。

规划状态为「草案」时：
- 现有任务与里程碑是待核实内容，不直接当作实施依据。
- 核对目标、范围、验收条件和近期行动，
  区分「用户明确要求」「已核实事实」「待确认假设」。
- 能从项目资料核实的自行核实；影响方向的关键问题再向用户提问。
- 向用户展示规划摘要并请求确认。摘要包含：目标、范围与不做事项、
  验收条件、阶段里程碑、近期任务前三项、待确认假设。
- 只有用户在看到摘要后明确同意（如「确认」「可以，就这样」），才视为规划确认。
- 本轮需求本身已明确给出范围与验收要求时，仅视为该范围的授权，
  不据此确认整个项目规划。
  含糊回复（「嗯」「再看看」）、用户创建项目时填写的一句目标，都不算确认。
- 确认后：补全 PROJECT.md、MILESTONES.md、TASKS.md，
  将 STATUS.md 规划状态改为「已确认」并写入确认记录，
  再把对应规划任务（新项目为 T-001）标为「已完成」。
- 尚未确认时：对应规划任务（新项目为 T-001）标为「待用户确认」，STATUS.md 保持「草案」。
- 不得自行确认草案。
- 本轮仅为核对与确认时，不修改业务代码。

规划状态为「已确认」时：
- 沿用与本轮相关的规划推进，不重复规划整个项目。
- 发现需求变化、事实冲突或验证失败时，说明影响并调整相关部分。
- 涉及目标、范围或验收条件的重大变更，在用户确认前
  把规划状态改回「草案」，并在 HANDOFF.md 写明原因。

4. 资料职责
PROJECT.md 稳定背景；MEMORY.md 只存已验证的长期决策与经验；
STATUS.md 当前阶段、规划状态、阻塞；
TASKS.md 执行任务、顺序、验收条件、状态、证据，是「下一步」的唯一来源；
MILESTONES.md 阶段成果与验收条件，草案须标注；
HANDOFF.md 追加当轮实际改动与验证证据，不列下一步。
其他文件提到后续行动时，引用 TASKS.md 的任务编号。
状态字段只使用模板中规定的取值。
应用业务任务以 selfManger 的 SQLite 为准；
不修改自动生成的任务快照，不建立重复的业务任务清单。

5. 执行与收尾
- 遵守本轮范围和项目已有授权，保留用户内容、任务编号与完成状态。
- 创建前先查重。
- {{CODE_PROJECT_GUIDANCE}}
- 提交、合并等操作以 AGENTS.md 中的项目授权为准；没有明确授权时不提交。
- 只要求了解、分析或文档时，不自动安装、启动或修改业务代码。
- 按变更风险完成必要验证；不把计划、推测或未执行的检查写成已验证结果。
- 有实质进展时更新相关任务与 STATUS.md，并向 HANDOFF.md 追加记录；
  没有变化的文件不重复更新。
- 收尾说明：实际完成、验证结果、未完成事项；需要说明下一步时引用任务编号。

本轮需求：
（可留空；留空时按 TASKS.md 顺序推进。新项目先核对目标并请你确认规划。）
"""

REVIEW_SHORTCUT = """项目盘点与重规划：
对照 PROJECT.md、MILESTONES.md、TASKS.md 与项目实际文件、代码和运行结果，
列出差距：已完成但未记录、已记录但未完成、目标或范围已变化的部分。
给出调整后的规划摘要并请我确认。
确认前，STATUS.md 规划状态设为「草案」，不修改业务代码。
确认后更新相关文件，保留已有任务编号与完成状态。
"""

ACCEPTANCE_SHORTCUT = """阶段验收：验收里程碑 {{里程碑编号}}。
逐项对照 MILESTONES.md 中的验收条件，查找并检查实际证据（文件、测试、运行结果）。
输出：每项条件的结论与证据、缺口、总体结论。
结论写入 HANDOFF.md。里程碑状态改为「已验收」需要我明确同意；
有缺口时在 TASKS.md 新增对应任务，并关联该里程碑编号。
验收期间不修改业务代码。
"""

AGENT_WORKFLOW = """## 项目协作约定

- 先遵守适用 AGENTS.md，再按 agent/README.md 的唯一读取顺序接续。
- 当前阶段、规划状态与确认依据以 STATUS.md 为准；字段缺失或非法按草案核实。
- 草案经用户看到规划摘要并明确确认后才改为已确认；未确认的规划任务停在待用户确认。
- 下一步行动只在 agent/TASKS.md 维护；其他文件只引用任务编号。
- PROJECT 保存稳定背景；MEMORY 只存已验证的长期决策；HANDOFF 追加实际事实与证据。
- 本轮需求为空时执行 TASKS 中首项待办或进行中且无阻塞的任务；草案仅核对规划，不直接实施。
- 项目隔离，保留用户内容，创建前查重，不读凭据；并发按适用规则 CLAIM/RELEASE。
- 只读或文档要求优先，不自动安装、启动或改业务代码。归档项目先恢复后推进。
- 提交、合并遵守项目明确授权；未授权不自动提交，不自动推送或发布。
"""

TASK_FORMAT = """## 任务与项目协作资料

- Agent 执行事项与顺序以 agent/TASKS.md 为准，它是下一步行动的唯一来源。
- 应用业务任务以 selfManger 的 SQLite 为准；任务/项目任务.md 为单向快照，不直接修改。
- 不创建 TASKS-AI.md / TASKS-MANUAL.md 或其他重复业务任务清单；历史文件保留。
- 里程碑记录阶段成果及验收条件；STATUS 不列任务明细；HANDOFF 不另列下一步。
"""
AGENT_WORKFLOW += "\n" + TASK_FORMAT


def project_prompt(name: str, identity: str, directory: str, request="", references=()) -> str:
    text = MAIN_PROMPT.replace("{{CODE_PROJECT_GUIDANCE}}", CODE_PROJECT_GUIDANCE)
    for key, value in {"NAME": name, "ID": identity, "PATH": directory}.items():
        text = text.replace("{{" + key + "}}", value)
    if references:
        text = text.replace("\n2. 确定本轮行动", "\n本轮另请参考以下项目内文件：\n"
                            + "".join(f"- {path}\n" for path in references) + "\n2. 确定本轮行动", 1)
    if request.strip():
        text = text[:text.rindex("本轮需求：")] + "本轮需求：\n" + request.strip() + "\n"
    return "约定版本：" + CONVENTION_VERSION + "\n\n" + text


def prompt_document() -> str:
    return ("# {{NAME}} AI 提示词\n\n## 接手项目（唯一日常入口）\n\n```text\n"
            + project_prompt("{{NAME}}", "{{ID}}", "{{PATH}}") + "```\n\n"
            + "## 可选快捷指令\n\n将所需指令填入主提示词的本轮需求，不要同时执行全部指令。\n\n"
            + "### 项目盘点与重规划\n\n```text\n" + REVIEW_SHORTCUT + "```\n\n"
            + "### 阶段验收\n\n```text\n" + ACCEPTANCE_SHORTCUT + "```\n")
