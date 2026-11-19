"""Pure project Markdown parsers and read models; no Qt dependencies."""
from __future__ import annotations

import re
from datetime import date

from .domain import UserError
from .project_workspaces import STATES
from .workbench import frontmatter


def outside_fences(text):
    """Keep line positions while ignoring fenced examples in counts and section parsing."""
    marker, length = "", 0
    for line in text.splitlines(keepends=True):
        fence = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line.rstrip("\r\n"))
        if marker:
            if fence and fence[1][0] == marker and len(fence[1]) >= length and not fence[2].strip():
                marker = ""
            yield "\n" if line.endswith("\n") else ""
        elif fence:
            marker, length = fence[1][0], len(fence[1])
            yield "\n" if line.endswith("\n") else ""
        else:
            yield line


def sections(text, level=2):
    """Return original level-two sections, including Markdown and nested headings."""
    _, body = frontmatter(text)
    original = body.splitlines(keepends=True)
    starts = [(i, m[1].strip()) for i, line in enumerate(outside_fences(body))
              if (m := re.match(r"^" + "#" * level + r" (.+?)\s*#*\s*$", line))]
    return [(name, "".join(original[start + 1:starts[i + 1][0] if i + 1 < len(starts) else len(original)]).strip())
            for i, (start, name) in enumerate(starts)]


def dated_handoff_entries(text):
    dated = [(match[0], title, body) for title, body in sections(text)
             if not re.match(r"^(?:CLAIM|RELEASE)\b", title, re.I)
             and (match := re.search(r"\d{4}-\d{2}-\d{2}", title))]
    dated.sort(key=lambda entry: entry[0])
    return [(title, body) for _, title, body in dated]


def overview_snapshot(status, handoff, summaries):
    metadata, _ = frontmatter(status)
    blocks = sections(status)
    def find(words, default):
        return "\n\n".join(body for name, body in blocks if any(word in name for word in words)) or default
    risks = []
    for line in outside_fences(status):
        if re.match(r"^\s*[-*+]\s+(?:\*\*)?(?:阻塞(?:/待决定)?|风险|待确认|待决策)[：:]", line):
            risks.append(line.strip())
    entries = dated_handoff_entries(handoff)
    checklist = {"tasks": [], "total": 0,
                 "done": 0, "in_progress": 0, "pending": 0, "overdue": 0, "progress": 0}
    latest_summary = summaries[-1] if summaries else ""
    brief = [(title, body) for title, body in sections(latest_summary, 3)
             if title in {"完成内容", "验证结果", "下一阶段计划"} and body.strip()]
    summary = "\n\n".join("**" + title + "**\n\n" + body for title, body in brief)
    if not summary:
        summary = re.sub(r"(?m)^## .+\n|^\*\*阶段总结：.+\n|^阶段：.+\n", "", latest_summary).strip()
    progress = find(("进度", "当前状态", "进展"), "尚未填写进展，完整记录可查看状态原文。")
    progress = re.sub(r"(?m)(生命周期[：:]\s*)([a-z]+)", lambda m: m[1] + STATES.get(m[2], m[2]), progress)
    recent = []
    for title, body in reversed(entries[-3:]):
        first = next((line.strip().lstrip("- ") for line in body.splitlines()
                      if line.strip() and not re.match(r"^\s*#{1,6}\s", line)), "")
        display_title = re.sub(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):\d{2}(?:[+-]\d{2}:\d{2}|Z)?", r"\1 \2", title)
        recent.append((display_title, first))
    return {
        "goals": find(("目标", "验收"), "尚未填写目标与验收。可编辑当前状态补充。"),
        "progress": progress,
        "risks": find(("风险", "阻塞", "待确认", "待决策"), "\n".join(risks) or "状态文件中尚未单独登记风险或待确认项。"),
        "next": "应用任务由 SQLite 管理；请在任务页查看和编辑。",
        "summary": summary or "还没有阶段总结。点击“写阶段总结”，记录本阶段的完成内容、验证和下一阶段计划。",
        "recent": "\n\n".join(f"- **{title}**\n\n  {detail[:100]}" for title, detail in recent),
        "recent_entries": recent,
        "updated": str(metadata.get("updated") or "未注明"), "logs": len(entries), "checklist": checklist,
    }


MILESTONE_FIELDS = {
    "id": {"编号", "里程碑编号"}, "name": {"里程碑", "名称", "标题", "阶段成果"},
    "criteria": {"验收条件"}, "date": {"目标日期", "日期", "截止日期"},
    "status": {"状态"}, "evidence": {"验收证据"},
}
MILESTONE_PLACEHOLDERS = {"", "无", "待补", "待定", "未验证"}
MILESTONE_STATES = ("草案", "未开始", "进行中", "已验收")
LEGACY_MILESTONE_STATES = ("待开始", "进行中", "已完成")


def milestone_cells(line):
    """Return raw cells, preserving leading/trailing pipes and cell whitespace."""
    parts = split_milestone_line(line)
    return parts[1:-1] if not parts[-1].strip() else parts[1:]


def split_milestone_line(line):
    parts, start = [], 0
    for match in re.finditer(r"\\[^\r\n]|\|", line):
        if match[0] == "|":
            parts.append(line[start:match.start()])
            start = match.end()
    return [*parts, line[start:]]


def replace_milestone_cell(cell, value):
    text = cell.rstrip("\r\n")
    newline = cell[len(text):]
    leading = text[:len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()):]
    if not text.strip():
        leading, trailing = " ", " "
    return leading + value.replace("|", "&#124;") + trailing + newline


def milestone_tables(text):
    """Track the Markdown table ranges and known columns without rewriting other text."""
    tables, current = [], None
    for index, line in enumerate(outside_fences(text)):
        if not line.lstrip().startswith("|"):
            current = None
            continue
        cells = milestone_cells(line)
        normalized = [re.sub(r"[*`_ ]", "", cell.strip()) for cell in cells]
        if current is None:
            columns = {key: normalized.index(value) for key, names in MILESTONE_FIELDS.items()
                       for value in normalized if value in names}
            if "name" in columns:
                current = {"start": index, "end": index + 1, "width": len(cells), "columns": columns, "rows": []}
                tables.append(current)
            continue
        current["end"] = index + 1
        if cells and all(re.fullmatch(r":?-{3,}:?", cell.strip()) for cell in cells):
            continue
        columns = current["columns"]
        name = columns["name"]
        if name >= len(cells) or not cells[name].strip():
            continue
        values = {key: cells[pos].strip().replace("\\|", "|").replace("&#124;", "|") if pos < len(cells) else ""
                  for key, pos in columns.items()}
        status = columns.get("status")
        acceptance = "evidence" in columns
        values.update(line_number=index + 1, status_column=status, acceptance_schema=acceptance,
                      editable=len(cells) == current["width"],
                      status_editable=status is not None and status < len(cells) and (
                          not acceptance or (values["status"] in MILESTONE_STATES[1:]
                                             and values["evidence"] not in MILESTONE_PLACEHOLDERS)))
        current["rows"].append({**dict.fromkeys(MILESTONE_FIELDS, ""), **values})
    return tables


def milestone_rows(text):
    """Extract milestone rows from the user's Markdown tables."""
    return [row for table in milestone_tables(text) for row in table["rows"]]


def edit_milestone_table(source, values, line_number=None):
    """Change one row or append to the sole recognized table, keeping other bytes."""
    bom = "\ufeff" if source.startswith("\ufeff") else ""
    source = source.removeprefix("\ufeff")
    lines = source.splitlines(keepends=True)
    tables = milestone_tables(source.replace("\r\n", "\n").replace("\r", "\n"))
    if line_number is None:
        if len(tables) != 1:
            raise UserError("未找到唯一的里程碑表格，请先在 Obsidian 中检查文档。")
        table, row = tables[0], None
    else:
        match = next(((table, row) for table in tables for row in table["rows"]
                      if row["line_number"] == line_number and row["editable"]), None)
        if not match:
            raise UserError("里程碑表格行无法编辑，请先在 Obsidian 中检查该行。")
        table, row = match
    columns = table["columns"]
    supplied = {key: str(values[key]).strip() for key in columns if key in values}
    if any("\n" in value or "\r" in value or len(value) > 2000 for value in supplied.values()):
        raise UserError("每个里程碑字段最多 2000 字，且须为单行。")
    fields = {**(row or {}), **supplied}
    if not fields.get("name"):
        raise UserError("请输入里程碑名称。")
    if supplied.get("date") and supplied["date"] != (row or {}).get("date"):
        try:
            if date.fromisoformat(supplied["date"]).isoformat() != supplied["date"]:
                raise ValueError
        except ValueError as exc:
            raise UserError("目标日期请填写 YYYY-MM-DD，或留空。") from exc
    if "status" in columns:
        acceptance = "evidence" in columns
        allowed = MILESTONE_STATES if acceptance else LEGACY_MILESTONE_STATES
        status = fields.get("status", "")
        if status not in allowed and status != (row or {}).get("status"):
            raise UserError("请选择有效的里程碑状态。")
        proof = fields.get("evidence", "")
        proof_changed = not row or status != row["status"] or proof != row["evidence"]
        if acceptance and status == "已验收" and proof_changed and proof in MILESTONE_PLACEHOLDERS:
            raise UserError("标为已验收前，请填写验收证据。")
    if "id" in columns:
        used = {other["id"].casefold() for table_entry in tables for other in table_entry["rows"]
                if not row or other["line_number"] != line_number}
        identity = fields.get("id", "")
        if row and row["id"] and row["id"] != identity:
            raise UserError("已经分配的里程碑编号用于关联任务，请保留原编号。")
        if not identity and not row:
            number = 1
            while f"m-{number:03d}" in used:
                number += 1
            supplied["id"] = identity = f"M-{number:03d}"
        if identity and identity.casefold() in used and identity != (row or {}).get("id"):
            raise UserError("里程碑编号已存在，请使用不同的编号。")

    if row:
        parts = split_milestone_line(lines[line_number - 1])
        for key, value in supplied.items():
            if value == row[key]:
                continue
            index = columns[key] + 1
            parts[index] = replace_milestone_cell(parts[index], value)
        lines[line_number - 1] = "|".join(parts)
    else:
        index = table["end"]
        newline = next((line[len(line.rstrip("\r\n")):] for line in lines if line.endswith(("\r", "\n"))), "\n")
        if not lines[index - 1].endswith(("\r", "\n")):
            lines[index - 1] += newline
        cells = [""] * table["width"]
        for key, value in supplied.items():
            cells[columns[key]] = value.replace("|", "&#124;")
        lines.insert(index, "| " + " | ".join(cells) + " |" + newline)
    return bom + "".join(lines)


def delete_milestone_row(source, line_number):
    """Remove one recognized milestone table row while preserving all other bytes."""
    bom = "\ufeff" if source.startswith("\ufeff") else ""
    source = source.removeprefix("\ufeff")
    lines = source.splitlines(keepends=True)
    tables = milestone_tables(source.replace("\r\n", "\n").replace("\r", "\n"))
    match = next(((table, row) for table in tables for row in table["rows"]
                  if row["line_number"] == line_number and row["editable"]), None)
    if not match:
        raise UserError("里程碑表格行无法删除，请先在 Obsidian 中检查该行。")
    del lines[line_number - 1]
    return bom + "".join(lines)


def milestone_snapshot(rows, today=None):
    """Summarize milestone completion for project progress displays."""
    today = today or date.today()
    done_states = {"已验收", "已完成", "完成", "completed", "complete", "done"}
    active_states = {"进行中", "处理中", "in_progress", "active"}
    overdue_states = {"逾期", "已逾期", "overdue", "late"}
    done = active = overdue = 0
    for row in rows:
        status = str(row.get("status", "")).strip().casefold()
        if status in done_states:
            done += 1
        elif status in active_states:
            active += 1
        elif status in overdue_states:
            overdue += 1
        else:
            try:
                due = date.fromisoformat(str(row.get("date", "")).strip())
            except ValueError:
                due = None
            overdue += int(due is not None and due < today)
    total = len(rows)
    pending = max(0, total - done - active - overdue)
    return {"total": total, "done": done, "in_progress": active, "pending": pending,
            "overdue": overdue, "progress": round(done * 100 / total) if total else 0}
