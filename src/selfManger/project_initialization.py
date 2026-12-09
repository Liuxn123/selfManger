"""Small, file-based project initialization plans; never execute resource scripts."""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

from .domain import UserError
from .project_prompts import CODE_DIRECTORY, CODE_PROJECT_GUIDANCE
from .project_skill_copies import skill_destination


BASE_RULES = ""
PROJECT_DIRECTORY_PROFILES = {
    "general": (),
    "code": tuple(f"{CODE_DIRECTORY}/{name}" for name in ("src", "tests", "scripts")),
    "data": ("数据/原始", "数据/处理", f"{CODE_DIRECTORY}/notebooks", f"{CODE_DIRECTORY}/src", "报告"),
    "research": ("研究", "报告", "参考资料"),
    "content": ("素材", "输出"),
}
PROJECT_TYPE_PROFILES = {
    "Python": "code", "Web": "code", "桌面应用": "code",
    "数据分析": "data", "研究/报告": "research", "内容/设计": "content",
}
DEFAULT_PROJECT_LAYOUT = {
    "schema_version": 1, "initial_state": "active",
    "management_directories": ["笔记", "任务", "文档"],
    "vault_subdirs": ["笔记", "任务", "文档"],
}
# Compatibility exports for callers without a workspace (for example template tools).
MANAGEMENT_DIRECTORIES = tuple(DEFAULT_PROJECT_LAYOUT["management_directories"])
VAULT_DIRECTORIES = tuple(DEFAULT_PROJECT_LAYOUT["vault_subdirs"])


def load_project_defaults(workspace=None) -> dict:
    """Read new-project defaults; never apply these to existing registry entries."""
    from .project_skill_copies import _linked
    value = copy.deepcopy(DEFAULT_PROJECT_LAYOUT)
    if workspace is not None:
        path = Path(workspace) / "agent/templates/project-defaults.json"
        for parent in (path.parent.parent, path.parent, path):
            if (parent.exists() or parent.is_symlink()) and _linked(parent):
                raise UserError("项目默认配置不能经过目录联接或符号链接。")
        if path.exists():
            try:
                value = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as exc:
                raise UserError("无法读取项目默认配置。") from exc
    if (not isinstance(value, dict) or set(value) != set(DEFAULT_PROJECT_LAYOUT)
            or value.get("schema_version") != 1
            or not isinstance(value.get("initial_state"), str)
            or value["initial_state"] not in {"candidate", "active", "paused"}):
        raise UserError("项目默认配置格式或初始生命周期无效。")
    for key in ("management_directories", "vault_subdirs"):
        names = value[key]
        if (not isinstance(names, list) or not names
                or any(not isinstance(name, str) or not name or name.startswith(".")
                       or name.endswith((".", " ")) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
                       or name.casefold().split(".")[0] in DEVICE_NAMES for name in names)
                or len({name.casefold() for name in names}) != len(names)):
            raise UserError("项目默认目录必须是不重复的安全子目录名。")
    if ("任务" not in value["management_directories"]
            or not value["vault_subdirs"]
            or not set(value["vault_subdirs"]).issubset(value["management_directories"])):
        raise UserError("管理目录必须包含任务；Vault 默认范围必须非空且属于管理目录。")
    return value


BUILTIN_TEMPLATES = (
    {"schema_version": 1, "id": "general", "name": "通用项目", "rules": BASE_RULES, "files": {}},
)
RESERVED = {"readme.md", "agents.md", "claude.md", "plan.md", "progress.md", "agent", ".selfmanger"}
DEVICE_NAMES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def _text(value, label, limit=100_000):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise UserError(f"{label}必须是文本且不超过 {limit} 字符。")
    return value


def validate_template(value: dict) -> dict:
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise UserError("初始化模板需要 schema_version: 1 的 JSON 对象。")
    if set(value) - {"schema_version", "id", "name", "rules", "files"}:
        raise UserError("模板包含不支持的字段；只支持 schema_version/id/name/rules/files。")
    identity = _text(value.get("id"), "模板编号", 80)
    name = _text(value.get("name"), "模板名称", 120).strip()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", identity) or not name:
        raise UserError("模板需要非空名称和英文/数字/下划线/连字符编号。")
    rules = _text(value.get("rules", ""), "开发规范")
    files = value.get("files", {})
    if not isinstance(files, dict) or len(files) > 30:
        raise UserError("模板 files 必须是至多 30 个相对路径与文本组成的对象。")
    normalized, paths = {}, set()
    for relative, content in files.items():
        relative = _text(relative, "模板文件路径", 240).replace("\\", "/")
        parts = relative.split("/")
        if any(not p or p in {".", ".."} or re.search(r'[<>:"|?*\x00-\x1f]', p)
               or p.endswith((".", " ")) or p.split(".")[0].casefold() in DEVICE_NAMES
               or (p.startswith(".") and relative not in {".gitignore", CODE_DIRECTORY + "/.gitignore"}) for p in parts):
            raise UserError("模板文件路径无效或指向隐藏配置目录：" + relative)
        if parts[0].casefold() in RESERVED:
            raise UserError("模板不能覆盖项目管理文件：" + relative)
        if relative.casefold() == "任务/项目任务.md":
            raise UserError("模板不能覆盖由 SQLite 生成的项目任务备份：" + relative)
        folded = relative.casefold()
        if folded in paths or any(folded.startswith(p + "/") or p.startswith(folded + "/") for p in paths):
            raise UserError("模板文件路径重复或文件/目录冲突：" + relative)
        paths.add(folded)
        normalized[relative] = _text(content, "模板文件内容")
    if len(rules) + sum(map(len, normalized.values())) > 500_000:
        raise UserError("模板规范和文件内容总计不能超过 500000 字符。")
    return {"schema_version": 1, "id": identity, "name": name, "rules": rules, "files": normalized}


def load_template(path: Path) -> dict:
    if not path.is_file() or path.stat().st_size > 1_000_000:
        raise UserError("请选择不超过 1 MB 的 JSON 模板文件。")
    try:
        return validate_template(json.loads(path.read_text(encoding="utf-8-sig")))
    except (UnicodeError, ValueError) as exc:
        raise UserError("模板不是有效的 UTF-8 JSON 文件。") from exc


def load_rules(path: Path) -> str:
    """Read and validate a bounded UTF-8 development-rules file."""
    path = Path(path).expanduser()
    if not path.is_file() or path.stat().st_size > 400_000:
        raise UserError("规范文件需要是最多 100000 字符的 UTF-8 文本（文件不超过 400 KB）。")
    with path.open("rb") as source:
        data = source.read(400_001)
    if len(data) > 400_000:
        raise UserError("规范文件需要是最多 100000 字符的 UTF-8 文本（文件不超过 400 KB）。")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError as exc:
        raise UserError("规范文件不是有效的 UTF-8 文本。") from exc
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    validate_selection({"rules": text})
    return text


def save_template(path: Path, value: dict) -> Path:
    """Export one validated template without replacing an existing file."""
    template = validate_template(value)
    target = Path(path).expanduser()
    try:
        with target.open("x", encoding="utf-8", newline="\n") as output:
            output.write(json.dumps(template, ensure_ascii=False, indent=2) + "\n")
    except FileExistsError as exc:
        raise UserError("目标模板文件已存在；请选择新文件名。") from exc
    return target


def validate_selection(value: dict | None, *, check_sources=False, layout=None) -> dict:
    if value is None:
        value = {"template": copy.deepcopy(BUILTIN_TEMPLATES[0])}
    if not isinstance(value, dict) or set(value) - {
            "template", "rules", "skills", "project_type", "technology_stack", "vault_subdirs",
            "project_profile", "project_directories"}:
        raise UserError("项目初始化选择格式无效。")
    template = validate_template(value.get("template", BUILTIN_TEMPLATES[0]))
    rules = _text(value.get("rules", template["rules"]), "开发规范")
    if len(rules) + sum(map(len, template["files"].values())) > 500_000:
        raise UserError("选定规范和模板文件内容总计不能超过 500000 字符。")
    project_type = _text(value.get("project_type", "通用项目"), "项目类型", 80).strip() or "通用项目"
    technology_stack = _text(value.get("technology_stack", "待补"), "开发技术栈", 240).strip() or "待补"
    profile = PROJECT_TYPE_PROFILES.get(project_type, "general")
    layout = layout or load_project_defaults()
    allowed = layout["management_directories"]
    vault_subdirs = value.get("vault_subdirs", list(layout["vault_subdirs"]))
    if (not isinstance(vault_subdirs, list) or not vault_subdirs or len(vault_subdirs) > len(allowed)
            or any(not isinstance(name, str) or name not in allowed for name in vault_subdirs)
            or len(set(vault_subdirs)) != len(vault_subdirs)):
        raise UserError("Obsidian 项目入口只能选择已批准的轻量管理目录，且至少选择一个目录。")
    result = {"template": template, "rules": rules, "skills": [],
              "project_type": project_type, "technology_stack": technology_stack,
              "project_profile": profile,
              "project_directories": list(PROJECT_DIRECTORY_PROFILES[profile]),
              "vault_subdirs": list(vault_subdirs)}
    for kind in ("skills",):
        entries = value.get(kind, [])
        if not isinstance(entries, list) or len(entries) > 100:
            raise UserError("每类最多选择 100 个资源。")
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise UserError("初始化资源必须是对象。")
            item = {key: _text(entry.get(key, ""), "资源字段", 2000)
                    for key in ("id", "name", "path", "agent")}
            if not item["name"].strip():
                raise UserError("资源名称不能为空。")
            if kind == "skills" and not item["path"]:
                raise UserError("Skill 需要已有目录路径。")
            if item["path"]:
                source = Path(item["path"]).expanduser()
                if not source.is_absolute():
                    raise UserError("资源来源必须是绝对路径。")
                item["path"] = str(source)
                if check_sources:
                    if kind == "skills" and (not source.is_dir() or not (source / "SKILL.md").is_file()):
                        raise UserError("已有 Skill 不可用或缺少 SKILL.md：" + item["name"])
            key = os.path.normcase(item["path"])
            if key not in seen:
                seen.add(key)
                result[kind].append(item)
    destinations = [skill_destination(item).casefold() for item in result["skills"]]
    if len(set(destinations)) != len(destinations):
        raise UserError("选中的 Skills 有同名目录，请仅选择一个版本后创建。")
    return result


def _location(source: str, directory: Path) -> dict:
    if not source:
        return {}
    try:
        return {"base": "project", "path": Path(os.path.relpath(source, directory)).as_posix()}
    except ValueError:  # Different Windows drives cannot have a relative path.
        return {"base": "absolute", "path": source}


def template_file_destinations(selection: dict, layout: dict) -> dict[str, str]:
    files = selection["template"]["files"]
    if selection["project_profile"] not in {"code", "data"}:
        return files
    root_directories = {name.casefold() for name in layout["management_directories"]}
    root_directories.update({CODE_DIRECTORY, "数据", "报告"})
    generated_directories = {name.casefold() for name in selection["project_directories"]}
    destinations = {}
    used = set()
    for path, content in files.items():
        head, _, tail = path.partition("/")
        destination = path if tail and head.casefold() in root_directories else f"{CODE_DIRECTORY}/{path}"
        folded = destination.casefold()
        if (any(value == folded or value.startswith(folded + "/") for value in generated_directories)
                or folded in used or any(folded.startswith(value + "/") or value.startswith(folded + "/")
                                         for value in used)):
            raise UserError("调整到代码目录后，模板文件路径重复或冲突：" + destination)
        used.add(folded)
        destinations[destination] = content
    return destinations


def initialization_files(selection: dict, directory: Path, replacements: dict[str, str], *,
                         layout: dict | None = None) -> tuple[str, dict[str, str]]:
    """Return additional AGENTS text and exact new files, without filesystem mutation."""
    def render(text):
        size = len(text)
        for key, value in replacements.items():
            token = "{{" + key + "}}"
            size += text.count(token) * (len(value) - len(token))
        if size > 500_000:
            raise UserError("模板占位符展开后单个文件不能超过 500000 字符。")
        return re.sub(r"\{\{(NAME|ID|GOAL|DATE)\}\}", lambda m: replacements[m[1]], text)

    template_files = template_file_destinations(selection, layout or DEFAULT_PROJECT_LAYOUT)
    config = {"schema_version": 1, "project_id": replacements["ID"],
              "project_type": selection["project_type"], "technology_stack": selection["technology_stack"],
              "project_profile": selection["project_profile"],
              "project_directories": selection["project_directories"],
              "vault_subdirs": selection["vault_subdirs"],
              "template": {"id": selection["template"]["id"], "name": selection["template"]["name"],
                           "files": list(template_files)},
              "rules": {"path": "AGENTS.md"}, "skills": []}
    lines = ["# 项目创建资源", "", "选中的 Skills 安装到项目级 Agent Skills 发现目录。复制不会修改原有技能或全局 Agent 配置。",
             "Codex 从 AGENTS.md 与 .agents/skills 接入；Claude Code 从 CLAUDE.md 导入共享规则并发现 .claude/skills。其他 Agent 请手动指定文件或使用已有规则配置。",
             "项目技能副本可随项目迁移；技能来源记录迁移后请核对。", "", "## 项目 Skills 副本", ""]
    for kind in ("skills",):
        for entry in selection[kind]:
            record = {key: entry[key] for key in ("id", "name", "agent") if entry[key]}
            record["location"] = _location(entry["path"], directory)
            if kind == "skills":
                record["source"] = record["location"]
                record["location"] = {"base": "project", "path": skill_destination(entry)}
                record["storage"] = "copy"
                record["loading"] = "project-native"
                record["discovery"] = [".agents/skills", ".claude/skills"]
            config[kind].append(record)
            location = record["location"].get("path", "")
            lines.append(f"- {entry['name']}：`{location}`；同步安装到 Codex `.agents/skills` 与 Claude Code `.claude/skills` 项目目录，按任务需要加载，不自动执行技能脚本。")
        if not selection[kind]:
            lines.append("未选择。")
    files = {path: render(text) for path, text in template_files.items()}
    files[".selfManger/config.json"] = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
    files[".selfManger/RESOURCES.md"] = "\n".join(lines) + "\n"
    from .project_templates import BUILTIN_WORKFLOW_SKILL, BUILTIN_WORKFLOW_SKILL_NAME
    selected_skill_names = {skill_destination(entry).casefold() for entry in selection["skills"]}
    if BUILTIN_WORKFLOW_SKILL_NAME.casefold() not in selected_skill_names:
        files[f".agents/skills/{BUILTIN_WORKFLOW_SKILL_NAME}/SKILL.md"] = BUILTIN_WORKFLOW_SKILL
        files[f".claude/skills/{BUILTIN_WORKFLOW_SKILL_NAME}/SKILL.md"] = BUILTIN_WORKFLOW_SKILL
    from .project_task_backup import render_project_task_backup
    files["任务/项目任务.md"] = render_project_task_backup(replacements["ID"], replacements["NAME"], [])
    parts = []
    if selection["project_profile"] in {"code", "data"}:
        parts.append("## Code Layout\n\n- " + CODE_PROJECT_GUIDANCE)
    custom_rules = render(selection["rules"]).strip()
    if custom_rules:
        parts.append(custom_rules)
    rules = ("\n\n" + "\n\n".join(parts) + "\n") if parts else ""
    return rules, files
