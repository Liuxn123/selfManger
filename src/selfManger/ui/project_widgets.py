"""Project dashboard widgets for shared tasks, user materials, and Markdown summaries."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, QRect, QPointF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
    QSizePolicy, QStyle, QFrame, QLabel, QGridLayout, QCheckBox, QProgressBar, QScrollArea,
    QToolButton, QMenu)

from ..project_read_models import milestone_snapshot
from .components import nav_icon
from .design import tokens, ui_color
from .today_widgets import TodayDelegate, COLORS, ROW_DATA, label, link

class PreviewLabel(QLabel):
    """Bound overview prose to two lines, retaining the original in a tooltip."""
    def __init__(self, text, name="TodayMuted", lines=2):
        super().__init__()
        self.original_text = str(text)
        self.lines = lines
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setToolTip(self.original_text)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._fit_text()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_text()

    def _fit_text(self):
        remaining = re.sub(r"\s+", " ", self.original_text).strip()
        metrics = self.fontMetrics()
        width = max(1, self.contentsRect().width())
        output = []
        for index in range(self.lines):
            if index == self.lines - 1 or metrics.horizontalAdvance(remaining) <= width:
                output.append(metrics.elidedText(remaining, Qt.TextElideMode.ElideRight, width))
                break
            low, high = 1, len(remaining)
            while low < high:
                middle = (low + high + 1) // 2
                if metrics.horizontalAdvance(remaining[:middle]) <= width:
                    low = middle
                else:
                    high = middle - 1
            output.append(remaining[:low])
            remaining = remaining[low:]
        self.setText("\n".join(output))
        self.setFixedHeight(metrics.lineSpacing() * len(output) + 4)


_PROJECT_TILE_GRADIENTS = (
    ("#4f6ef2", "#324ec9"),  # Indigo
    ("#f05972", "#d13350"),  # Rose
    ("#f2a33a", "#d47d17"),  # Amber
    ("#8862f2", "#653fd6"),  # Violet
    ("#22b587", "#0d8a64"),  # Emerald
)


class ProjectCardDelegate(TodayDelegate):
    def __init__(self, parent):
        super().__init__(parent, "project")
        self.row_height = 74

    def paint(self, painter, option, index):
        rect = option.rect.adjusted(2, 3, -2, -3)
        data = index.data(ROW_DATA) or {}
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        t = tokens()
        bg = t["surface"] if selected else t["surface"] if hovered else t["surface"]
        if selected:
            card_grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            card_grad.setColorAt(0.0, QColor(t["accent_soft"]))
            card_grad.setColorAt(1.0, QColor(t["surface"]))
            painter.setBrush(card_grad)
            painter.setPen(QPen(QColor(t["accent_border"]), 1.2))
        elif hovered:
            painter.setBrush(QColor(t["surface"]))
            painter.setPen(QPen(QColor(t["border_strong"]), 1))
        else:
            painter.setBrush(QColor(bg))
            painter.setPen(QPen(QColor(t["border"]), 1))
        painter.drawRoundedRect(rect, 10, 10)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            bar_grad = QLinearGradient(rect.x(), rect.y() + 12, rect.x(), rect.bottom() - 12)
            bar_grad.setColorAt(0.0, QColor(t["accent_top"]))
            bar_grad.setColorAt(1.0, QColor(t["accent_bottom"]))
            painter.setBrush(bar_grad)
            painter.drawRoundedRect(QRect(rect.x() + 2, rect.y() + 13, 3, rect.height() - 26), 1.5, 1.5)
        tile = QRect(rect.x() + 13, rect.y() + 14, 34, 34)
        top_hex, bot_hex = _PROJECT_TILE_GRADIENTS[data.get("position", 0) % len(_PROJECT_TILE_GRADIENTS)]
        tile_grad = QLinearGradient(tile.topLeft(), tile.bottomRight())
        tile_grad.setColorAt(0.0, QColor(top_hex))
        tile_grad.setColorAt(1.0, QColor(bot_hex))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tile_grad)
        painter.drawRoundedRect(tile, 9, 9)
        painter.drawPixmap(tile.x() + 9, tile.y() + 9, nav_icon(3, "#ffffff").pixmap(16, 16))
        x = tile.right() + 11
        width = max(40, rect.right() - x - 12)
        progress = data.get("progress")
        has_progress = isinstance(progress, (int, float)) and not isinstance(progress, bool)
        title_width = width - (44 if has_progress else 0)
        self.text(painter, QRect(x, rect.y() + 10, title_width, 21), data.get("name", ""), t["text"], True, 13)
        if has_progress:
            prog_val = max(0, min(100, int(progress)))
            prog_color = t["success"] if prog_val == 100 else t["accent_ink"] if prog_val > 0 else t["muted"]
            self.text(painter, QRect(rect.right() - 48, rect.y() + 11, 38, 18), f"{prog_val}%", prog_color, prog_val > 0, 11)
        self.text(painter, QRect(x, rect.y() + 32, width, 17), data.get("id", "") + " · " + data.get("state_label", ""), t["muted"], False, 11)
        # Subtle progress bar along the bottom of the card
        track = QRect(x, rect.bottom() - 9, width, 3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t["border"]))
        painter.drawRoundedRect(track, 1.5, 1.5)
        if has_progress and int(progress) > 0:
            fill_w = max(6, round(track.width() * min(100, int(progress)) / 100))
            fill_rect = QRect(track.x(), track.y(), fill_w, track.height())
            if int(progress) == 100:
                painter.setBrush(QColor(t["success"]))
            else:
                p_grad = QLinearGradient(fill_rect.topLeft(), fill_rect.topRight())
                p_grad.setColorAt(0.0, QColor(t["accent_top"]))
                p_grad.setColorAt(1.0, QColor(t["accent_bottom"]))
                painter.setBrush(p_grad)
            painter.drawRoundedRect(fill_rect, 1.5, 1.5)
        painter.restore()


class ProjectHero(QFrame):
    """Compact, theme-aware project header with an optional cover."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.cover_path = ""
        self._cover = QPixmap()

    def set_cover(self, path=""):
        self.cover_path = str(path or "")
        self._cover = QPixmap(self.cover_path) if self.cover_path else QPixmap()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        t = tokens()
        if not self._cover.isNull():
            scaled = self._cover.scaled(rect.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                        Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(rect, scaled, QRect((scaled.width() - rect.width()) // 2,
                                                   (scaled.height() - rect.height()) // 2,
                                                   rect.width(), rect.height()))
            shade = QColor(t["surface"])
            shade.setAlpha(205)
            painter.fillRect(rect, shade)
        else:
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor(t["hero_start"]))
            grad.setColorAt(0.55, QColor(t["hero_end"]))
            grad.setColorAt(1.0, QColor(t["surface"]))
            painter.fillRect(rect, grad)
            # Subtle ambient glow in the top-right corner
            glow = QRadialGradient(QPointF(rect.width() * 0.88, rect.height() * 0.15), max(160.0, rect.width() * 0.36))
            accent = QColor(t["accent"])
            accent.setAlpha(22)
            glow.setColorAt(0.0, accent)
            accent.setAlpha(0)
            glow.setColorAt(1.0, accent)
            painter.fillRect(rect, glow)
        painter.end()
        super().paintEvent(event)

    def fit(self):
        if self.layout():
            height = self.layout().totalHeightForWidth(self.width())
            self.setMinimumHeight(max(96, height if height >= 0 else self.layout().sizeHint().height()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class MilestoneRail(QWidget):
    def __init__(self, color, last=False, parent=None):
        super().__init__(parent)
        self.color, self.last = color, last
        self.setFixedWidth(20)
        self.setMinimumHeight(38)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(ui_color("border_strong"), 1.5))
        if not self.last:
            painter.drawLine(10, 14, 10, self.height())
        base = QColor(self.color)
        halo = QColor(base)
        halo.setAlpha(46)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(3, 3, 14, 14)
        painter.setBrush(base)
        painter.drawEllipse(6, 6, 8, 8)
        painter.end()


class ProjectOverview(QWidget):
    """Project dashboard made from the selected project's existing records."""
    def __init__(self, *, open_tasks, open_activity, open_materials, open_document,
                 open_milestone_document, edit_milestone, toggle_milestone, change_task, edit_task):
        super().__init__()
        self.change_task = change_task
        self.edit_task = edit_task
        self.toggle_milestone = toggle_milestone
        self.edit_milestone = edit_milestone
        self.open_document = open_document
        self.setObjectName("ProjectOverview")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(24)
        self.grid.setVerticalSpacing(0)
        root.addLayout(self.grid)
        self.main_column = QWidget()
        self.side_column = QWidget()
        self.side_column.setObjectName("ProjectContextRail")
        self.side_column.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)
        self.main_sections = QVBoxLayout(self.main_column)
        self.side_sections = QVBoxLayout(self.side_column)
        for layout in (self.main_sections, self.side_sections):
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
        self.side_sections.setContentsMargins(16, 0, 16, 0)
        self.brief_card, self.brief_body = self.card("项目说明", 3)
        self.tasks_card, self.tasks_body = self.card("任务", 9)
        self.task_shortcut = link("管理任务 →", open_tasks)
        self.tasks_card.layout().itemAt(0).layout().addWidget(self.task_shortcut)
        self.properties_card, self.properties_body = self.card("项目属性", 3)
        self.milestones_card, self.milestones_body = self.card("里程碑", 15)
        milestone_actions = self.milestones_card.layout().itemAt(0).layout()
        self.open_milestone_document = link("打开原文", open_milestone_document)
        self.add_milestone = link("＋ 添加", lambda: self.edit_milestone())
        self.add_milestone.setAccessibleName("添加里程碑")
        milestone_actions.addWidget(self.open_milestone_document)
        milestone_actions.addWidget(self.add_milestone)
        self.documents_card, self.documents_body = self.card(
            "近期笔记与资料", 10, "浏览 →", open_materials)
        self.activity_card, self.activity_body = self.card("最近动态", 3, "查看全部 →", open_activity)
        self._arrange_cards()

    def _arrange_cards(self):
        mode = "wide" if self.width() >= 720 else "narrow"
        if getattr(self, "layout_mode", None) != mode:
            self.layout_mode = mode
            self.grid.removeWidget(self.main_column)
            self.grid.removeWidget(self.side_column)
            self.grid.addWidget(self.main_column, 0, 0)
            self.grid.addWidget(self.side_column, 0 if mode == "wide" else 1, 1 if mode == "wide" else 0, alignment=Qt.AlignmentFlag.AlignTop)
            self.grid.setColumnStretch(0, 8)
            self.grid.setColumnStretch(1, 4 if mode == "wide" else 0)
        for layout in (self.main_sections, self.side_sections):
            while layout.count():
                layout.takeAt(0)
        for card in (self.brief_card, self.tasks_card, self.documents_card):
            self.main_sections.addWidget(card)
        for card in (self.properties_card, self.milestones_card, self.activity_card):
            self.side_sections.addWidget(card)
        self.main_sections.addStretch(1)
        self.side_sections.addStretch(1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange_cards()

    def card(self, title, icon, action=None, callback=None, title_widget=None, scrollable=False):
        # Cards may change visibility before their column layout is populated.
        # Keep them owned by the overview so they never appear as separate windows.
        frame = QFrame(self)
        frame.setObjectName("ProjectOverviewCard")
        frame.setMinimumWidth(0)
        frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0, 18, 0, 18)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        glyph = QLabel()
        tone = {"项目说明": "accent", "任务进展": "accent", "项目属性": "purple",
                "里程碑": "success", "任务": "accent",
                "项目资料": "warning", "最近动态": "accent"}.get(title, "accent")
        glyph.setPixmap(nav_icon(icon, tokens()[tone]).pixmap(16, 16))
        heading.addWidget(glyph)
        heading.addWidget(title_widget or label(title, "TodaySectionTitle"), 1)
        if action:
            button = link(action, callback)
            heading.addWidget(button)
        layout.addLayout(heading)
        body_widget = QWidget()
        body = QVBoxLayout(body_widget)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(6)
        if scrollable:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.viewport().setAutoFillBackground(False)
            scroll.viewport().setStyleSheet("background: transparent;")
            body_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            scroll.setWidget(body_widget)
            layout.addWidget(scroll, 1)
        else:
            layout.addWidget(body_widget, 1)
        return frame, body

    @staticmethod
    def clear(layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout():
                ProjectOverview.clear(item.layout())
                item.layout().deleteLater()

    @staticmethod
    def empty(layout, text):
        view = label(text, "TodayMuted")
        view.setWordWrap(True)
        view.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(view)

    def set_data(self, snapshot, project, project_info, agents, milestones=None, milestones_exists=False,
                 project_documents=None, milestones_text=""):
        checklist = snapshot["checklist"]
        self.task_shortcut.setText(f"全部 {checklist['total']} 项 →")
        self.clear(self.brief_body)
        description = str(project.get("description", "")).strip()
        brief = label(description[:360] + ("…" if len(description) > 360 else "") if description else "添加项目说明，记录目标、范围与预期成果。", "ProjectBriefText")
        brief.setTextFormat(Qt.TextFormat.PlainText)
        brief.setWordWrap(True)
        brief.setToolTip(description)
        self.brief_body.addWidget(brief)
        self.clear(self.tasks_body)
        if checklist["total"]:
            self.tasks_body.addWidget(label(
                f"已完成 {checklist['done']} · 进行中 {checklist['in_progress']} · 待处理 {checklist['pending']}",
                "TodayMuted"))
            progress = QProgressBar()
            progress.setObjectName("ProjectProgress")
            progress.setRange(0, checklist["total"])
            progress.setValue(checklist["done"])
            progress.setTextVisible(False)
            progress.setFixedHeight(5)
            self.tasks_body.addWidget(progress)
        else:
            self.task_shortcut.setText("添加任务 →")
        self.can_edit_tasks = project.get("state") == "active"
        pending = [task for task in checklist["tasks"] if not task["done"]]
        pending.sort(key=lambda task: task["status"] != "active")
        self._render_task_group(self.tasks_body, pending[:5])

        self.clear(self.properties_body)
        lifecycle = {"active": "进行中", "archived": "已归档", "unknown": "待检查",
                     "candidate": "待开展", "paused": "暂停", "completed": "已完成"}
        state = lifecycle.get(project.get("state"), "")
        period = " – ".join(str(project_info[key]) for key in ("start_date", "end_date") if project_info.get(key))
        tags = project_info.get("tags")
        members = project_info.get("members")
        for caption, value in (
                ("状态", state), ("当前阶段", project.get("phase")),
                ("优先级", {"high": "高", "medium": "中", "low": "低"}.get(project_info.get("priority"))),
                ("计划周期", period), ("仓库", project_info.get("repository")),
                ("标签", " · ".join(tag for tag in tags if isinstance(tag, str)) if isinstance(tags, list) else ""),
                ("负责人", project_info.get("owner")),
                ("成员", "、".join(name for name in members if isinstance(name, str)) if isinstance(members, list) else "")):
            if not value:
                continue
            line = QHBoxLayout()
            line.addWidget(label(caption, "TodayMuted"))
            if caption == "状态":
                badge = label(str(value), "ProjectLifecycleBadge")
                badge.setProperty("state", project.get("state", "unknown"))
                badge.setToolTip(str(value))
                line.addWidget(badge, 0)
                line.addStretch(1)
            else:
                property_value = PreviewLabel(str(value), "ProjectPropertyValue")
                property_value.setToolTip(str(value))
                line.addWidget(property_value, 1)
            self.properties_body.addLayout(line)
        milestone_items = milestones or []
        milestone_stats = milestone_snapshot(milestone_items)
        self.clear(self.milestones_body)
        can_edit_milestones = project.get("state") == "active"
        self.add_milestone.setVisible(can_edit_milestones)
        self.open_milestone_document.setVisible(milestones_exists)
        self.milestones_body.addWidget(label(
            f"{milestone_stats['done']} / {milestone_stats['total']} 已完成 · {milestone_stats['progress']}%",
            "PlanSummaryItem"))
        if milestone_items:
            for index, item in enumerate(milestone_items):
                line = QHBoxLayout(); line.setSpacing(8)
                done = item["status"].casefold() in {"已验收", "已完成", "完成", "completed", "done"}
                color = "#16a978" if done else "#2879f6"
                rail = MilestoneRail(color, index == len(milestone_items) - 1)
                line.addWidget(rail)
                details = QVBoxLayout(); details.setSpacing(2)
                title_row = QHBoxLayout(); title_row.setSpacing(5)
                check = QCheckBox()
                check.setObjectName("ProjectMilestoneCheck")
                check.setChecked(done)
                check.setEnabled(can_edit_milestones and item.get("status_editable", False))
                if not can_edit_milestones:
                    check.setToolTip("项目已归档，请先重新启用。")
                check.setAccessibleName("完成里程碑：" + item["name"])
                if can_edit_milestones:
                    if item.get("acceptance_schema"):
                        check.setToolTip("草案或缺少证据时请先在文档核对；勾选表示你确认验收，取消后为未开始。")
                    else:
                        check.setToolTip("取消完成后状态将设为“待开始”。" if done else "标记此里程碑为已完成。")
                def change_milestone_status(checked, row=dict(item), source=milestones_text,
                                            control=check, initial_done=done):
                    if self.toggle_milestone(row, checked, source):
                        control.setEnabled(False)
                    else:
                        control.blockSignals(True)
                        control.setChecked(initial_done)
                        control.blockSignals(False)
                check.toggled.connect(change_milestone_status)
                title_row.addWidget(check, 0, Qt.AlignmentFlag.AlignTop)
                name = PreviewLabel(item["name"], "ProjectMilestoneTitle")
                tooltip_parts = [item["name"]]
                if item.get("criteria"):
                    tooltip_parts.append("验收条件：" + item["criteria"])
                if item.get("evidence"):
                    tooltip_parts.append("验收证据：" + item["evidence"])
                name.setToolTip("\n".join(tooltip_parts))
                title_row.addWidget(name, 1)
                if can_edit_milestones and item.get("editable"):
                    edit = link("编辑", lambda _checked=False, row=item: self.edit_milestone(row))
                    edit.setAccessibleName("编辑里程碑：" + item["name"])
                    title_row.addWidget(edit)
                details.addLayout(title_row)
                meta_parts = [value for value in (item.get("status", ""), item.get("date", "")) if value]
                if item.get("evidence") and item.get("evidence") not in {"无", "待补", "待定", "未验证", "-"}:
                    meta_parts.append("证据：" + item["evidence"])
                detail_text = " · ".join(meta_parts)
                if detail_text:
                    meta_label = label(detail_text, "ProjectRowMeta")
                    meta_label.setWordWrap(True)
                    meta_label.setToolTip("\n".join(tooltip_parts))
                    details.addWidget(meta_label)
                if item.get("criteria"):
                    criteria_label = label("验收：" + item["criteria"], "ProjectRowMeta")
                    criteria_label.setWordWrap(True)
                    criteria_label.setToolTip("验收条件：" + item["criteria"])
                    details.addWidget(criteria_label)
                line.addLayout(details, 1)
                self.milestones_body.addLayout(line)
            self.milestones_body.addStretch(1)
        else:
            self.empty(self.milestones_body, "暂无里程碑。")

        self.clear(self.documents_body)
        materials = project_documents or []
        for material in materials[:3]:
            row = QFrame()
            row.setObjectName("ProjectMaterialRow")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(10, 8, 10, 8)
            row_layout.setSpacing(10)
            badge = QLabel()
            badge.setPixmap(nav_icon(9, tokens()["accent"]).pixmap(18, 18))
            row_layout.addWidget(badge)
            content = QVBoxLayout()
            content.setSpacing(2)
            name = link(material["name"], lambda _checked=False, value=material: self.open_document(value["relative"]))
            name.setObjectName("ProjectMaterialName")
            name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            name.setToolTip(material["relative"])
            content.addWidget(name)
            detail = label(" · ".join(value for value in (material["relative"].split("/", 1)[0], material.get("modified")) if value), "ProjectMaterialMeta")
            content.addWidget(detail)
            row_layout.addLayout(content, 1)
            open_button = link("打开 →", lambda _checked=False, value=material: self.open_document(value["relative"]))
            row_layout.addWidget(open_button)
            self.documents_body.addWidget(row)
        if not materials:
            self.empty(self.documents_body, "暂无笔记或资料。")

        self.documents_body.addStretch(1)

        self.clear(self.activity_body)
        entries = snapshot.get("recent_entries", [])
        if entries:
            for title, detail in entries:
                row = QVBoxLayout(); row.setSpacing(1)
                heading = PreviewLabel(title.strip(), "ProjectActivityTitle"); row.addWidget(heading)
                if detail:
                    row.addWidget(PreviewLabel(detail.strip(), "TodayMuted"))
                row.setSpacing(5)
                row.setContentsMargins(0, 0, 0, 12)
                self.activity_body.addLayout(row)
        else:
            self.empty(self.activity_body, "暂无按日期记录的项目交接。")
        agent_names = agents or []
        if agent_names:
            self.activity_body.addWidget(label("Agent · " + "、".join(agent_names), "TodayMuted"))
        self.activity_body.addStretch(1)
        self._arrange_cards()

    def _render_task_group(self, layout, tasks):
        if not tasks:
            self.empty(layout, "暂无待办任务。")
            return
        for task in tasks:
            row = QHBoxLayout()
            row.setSpacing(8)
            identity = task.get("task_id")
            title = str(task.get("text") or task.get("title") or "（无标题任务）").strip()
            mutable = self.can_edit_tasks and bool(identity)
            check = QCheckBox()
            check.setAccessibleName("完成任务：" + title)
            check.setEnabled(mutable)
            if mutable:
                def complete(checked, identity=identity, control=check):
                    if checked:
                        control.blockSignals(True)
                        control.setChecked(False)
                        control.blockSignals(False)
                        self.change_task(identity, "done")
                check.toggled.connect(complete)
            row.addWidget(check)
            view = link(title, lambda _checked=False, identity=identity: self.edit_task(identity))
            view.setObjectName("ProjectTaskText")
            view.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            view.setToolTip(title)
            view.setEnabled(mutable)
            row.addWidget(view, 1)
            if task.get("due_date"):
                row.addWidget(label(task["due_date"], "TodayMuted"))
            state = QToolButton()
            active = task["status"] == "active"
            state.setText("进行中" if active else "未开始")
            state.setEnabled(mutable and not task.get("repeat"))
            state.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(state)
            menu.addAction("未开始", lambda _checked=False, identity=identity: self.change_task(identity, "planned"))
            menu.addAction("进行中", lambda _checked=False, identity=identity: self.change_task(identity, "active"))
            state.setMenu(menu)
            row.addWidget(state)
            layout.addLayout(row)
