"""Project dashboard widgets for shared tasks, user materials, and Markdown summaries."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
    QTextBrowser, QSizePolicy, QStyle, QFrame, QLabel, QPushButton, QGridLayout,
    QCheckBox, QProgressBar, QScrollArea, QDialog, QDialogButtonBox, QListWidget, QListWidgetItem)

from ..project_read_models import (milestone_rows, milestone_snapshot, overview_snapshot,
                                   outside_fences, sections)
from .components import nav_icon
from .design import tokens, ui_color
from .today_widgets import Metric, TodayDelegate, COLORS, ROW_DATA, label, link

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


class ProjectCardDelegate(TodayDelegate):
    def __init__(self, parent):
        super().__init__(parent, "project")
        self.row_height = 66

    def paint(self, painter, option, index):
        rect = option.rect.adjusted(2, 2, -2, -2)
        data = index.data(ROW_DATA) or {}
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        bg = "accent_soft" if selected else "soft" if hovered else "surface"
        border = "accent" if selected else "border_strong" if hovered else "border"
        painter.setPen(QPen(ui_color(border), 1))
        painter.setBrush(ui_color(bg))
        painter.drawRoundedRect(rect, 8, 8)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ui_color("accent"))
            painter.drawRoundedRect(QRect(rect.x() + 2, rect.y() + 14, 3, rect.height() - 28), 1, 1)
        tile = QRect(rect.x() + 12, rect.y() + 15, 32, 32)
        color = COLORS[data.get("position", 0) % len(COLORS)]
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ui_color(color))
        painter.drawRoundedRect(tile, 7, 7)
        painter.drawPixmap(tile.x() + 8, tile.y() + 8, nav_icon(3, "#ffffff").pixmap(16, 16))
        x, width = tile.right() + 10, rect.width() - 64
        t = tokens()
        self.text(painter, QRect(x, rect.y() + 10, width - 42, 22), data.get("name", ""), t["text"], True, 13)
        progress = data.get("progress")
        if isinstance(progress, (int, float)) and not isinstance(progress, bool):
            prog_val = int(progress)
            prog_color = t["success"] if prog_val == 100 else t["accent"] if prog_val > 0 else t["muted"]
            self.text(painter, QRect(rect.right() - 44, rect.y() + 12, 40, 18), f"{prog_val}%", prog_color, prog_val > 0, 11)
        self.text(painter, QRect(x, rect.y() + 34, width, 18), data.get("id", "") + " · " + data.get("state_label", ""), t["muted"], False, 11)
        painter.restore()


class ProjectMetric(Metric):
    def __init__(self, title, color, icon):
        super().__init__(title, color, icon, "")
        self.layout().setContentsMargins(12, 10, 12, 10)
        self.icon.setFixedSize(32, 32)
        self.value.setObjectName("ProjectMetricValue")
        self.value.setWordWrap(True)
        self.value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(80)
        self.setMinimumHeight(64)


class ProjectMetrics(QWidget):
    def __init__(self, metrics):
        super().__init__()
        self.metrics = metrics
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for metric in metrics:
            row.addWidget(metric, 1)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 700
        for metric in self.metrics:
            metric.icon.setVisible(not compact)
            metric.note.setVisible(not compact)


class ProjectHero(QFrame):
    """Theme-aware project banner with a soft, vector-drawn mountain scene."""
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
        clip = QPainterPath()
        clip.addRoundedRect(rect, 14, 14)
        painter.setClipPath(clip)
        if not self._cover.isNull():
            scaled = self._cover.scaled(rect.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                        Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(rect, scaled, QRect((scaled.width()-rect.width())//2,
                                                   (scaled.height()-rect.height())//2,
                                                   rect.width(), rect.height()))
            shade = QColor("#f4f8ff"); shade.setAlpha(188); painter.fillRect(rect, shade)
        if self._cover.isNull():
            painter.fillRect(rect, ui_color("surface"))
        painter.end()
        super().paintEvent(event)

    def fit(self):
        if self.layout():
            height = self.layout().totalHeightForWidth(self.width())
            expanded = not hasattr(self, "description_widget") or not self.description_widget.parentWidget().isHidden()
            minimum = 190 if expanded else 96
            self.setMinimumHeight(max(minimum, height if height >= 0 else self.layout().sizeHint().height()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "body_grid"):
            narrow = self.width() < 760
            if getattr(self, "narrow", None) != narrow:
                self.narrow = narrow
                self.body_grid.removeWidget(self.description_widget)
                self.body_grid.removeWidget(self.facts_widget)
                self.body_grid.addWidget(self.description_widget, 0, 0)
                self.body_grid.addWidget(self.facts_widget, 1 if narrow else 0, 0 if narrow else 1)
                self.body_grid.setColumnStretch(0, 1 if narrow else 3)
                self.body_grid.setColumnStretch(1, 0 if narrow else 4)
        self.fit()


class MilestoneRail(QWidget):
    def __init__(self, color, last=False, parent=None):
        super().__init__(parent)
        self.color, self.last = color, last
        self.setFixedWidth(18)
        self.setMinimumHeight(38)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(ui_color("border"), 2))
        if not self.last:
            painter.drawLine(9, 10, 9, self.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.color))
        painter.drawEllipse(4, 4, 10, 10)
        painter.end()


class ProjectOverview(QWidget):
    """Project dashboard made from the selected project's existing records."""
    def __init__(self, open_tasks, edit_info, open_documents, open_milestones, toggle_task,
                 toggle_milestone, open_document, upload_document, browse_materials=None):
        super().__init__()
        self.browse_materials = browse_materials or self.show_all_materials
        self.toggle_task = toggle_task
        self.toggle_milestone = toggle_milestone
        self.open_document = open_document
        self.open_documents = open_documents
        self.upload_document_button = None
        self.materials = []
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
        self.summary_card, self.summary_body = self.card("任务进展", 9)
        self.task_shortcut = link("查看任务 →", open_tasks)
        self.summary_card.layout().itemAt(0).layout().addWidget(self.task_shortcut)
        self.properties_card, self.properties_body = self.card("项目属性", 3)
        self.milestones_card, self.milestones_body = self.card(
            "里程碑", 15, "查看全部 →", open_milestones)
        self.tasks_title = label("任务（0）", "TodaySectionTitle")
        self.tasks_card, self.tasks_body = self.card(
            "任务", 9, "管理任务 →", open_tasks, title_widget=self.tasks_title)
        self.tasks_body.setSpacing(6)
        self.materials_title = label("项目资料", "TodaySectionTitle")
        self.documents_card, self.documents_body = self.card(
            "项目资料", 10, "浏览资料 →", self.browse_materials, title_widget=self.materials_title)
        self.activity_card, self.activity_body = self.card("最近动态", 3, "查看全部 →", open_documents)
        self.tasks_card.has_tasks = False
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
        for card in (self.brief_card, self.summary_card, self.tasks_card, self.documents_card):
            show = card is not self.tasks_card or getattr(card, "has_tasks", False)
            card.setVisible(show)
            if show:
                self.main_sections.addWidget(card)
        for card in (self.properties_card, self.milestones_card, self.activity_card):
            self.side_sections.addWidget(card)
        self.main_sections.addStretch(1)
        self.side_sections.addStretch(1)

    def open_material(self, material):
        self.open_document(material["identity"])

    def show_all_materials(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("项目资料")
        dialog.resize(680, 480)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(f"{len(self.materials)} 项资料 · 双击打开原条目", "TodayMuted"))
        listing = QListWidget()
        listing.setWordWrap(True)
        for material in self.materials:
            row = QListWidgetItem(material["name"] + "\n" + material["detail"])
            row.setData(Qt.ItemDataRole.UserRole, material)
            listing.addItem(row)
        def opened(row):
            self.open_material(row.data(Qt.ItemDataRole.UserRole))
            dialog.accept()
        listing.itemDoubleClicked.connect(opened)
        layout.addWidget(listing, 1)
        if not self.materials:
            layout.addWidget(label("暂无项目文件。可从“添加资料”上传项目文件。", "TodayMuted"))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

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
        self.task_shortcut.setText(f"查看全部 {checklist['total']} 项 →")
        self.clear(self.brief_body)
        description = str(project.get("description", "")).strip()
        brief = label(description[:360] + ("…" if len(description) > 360 else "") if description else "添加项目说明，记录目标、范围与预期成果。", "ProjectBriefText")
        brief.setTextFormat(Qt.TextFormat.PlainText)
        brief.setWordWrap(True)
        brief.setToolTip(description)
        self.brief_body.addWidget(brief)
        self.clear(self.summary_body)
        if checklist['total']:
            counts = QHBoxLayout()
            counts.setSpacing(10)
            for title, value, tone in (("已完成", checklist['done'], "success"),
                                       ("进行中", checklist['in_progress'], "accent"),
                                       ("待处理", checklist['total']-checklist['done']-checklist['in_progress'], "warning")):
                tile = QFrame()
                tile.setObjectName("ProjectStatusTile")
                tile.setProperty("tone", tone)
                block = QVBoxLayout(tile)
                block.setContentsMargins(14, 10, 14, 10)
                block.setSpacing(3)
                number = label(str(value), "ProjectOverviewValue")
                number.setProperty("tone", tone)
                block.addWidget(number)
                block.addWidget(label(title, "TodayMuted"))
                counts.addWidget(tile, 1)
            self.summary_body.addLayout(counts)
            progress = QProgressBar()
            progress.setObjectName("ProjectProgress")
            progress.setRange(0, max(1, checklist['total']))
            progress.setValue(checklist['done'])
            progress.setTextVisible(False)
            progress.setFixedHeight(6)
            self.summary_body.addWidget(progress)
        else:
            self.empty(self.summary_body, "暂无任务 · 可在任务页添加下一步行动")
            self.task_shortcut.setText("添加任务 →")
        self.clear(self.properties_body)
        state = {"active": "进行中", "archived": "已归档", "unknown": "待检查"}.get(project.get("state"), "进行中")
        for caption, value in (("状态", state), ("负责人", project_info.get("owner") or "未分配"),
                               ("优先级", {"high":"高", "medium":"中", "low":"低"}.get(project_info.get("priority"), "未设置")),
                               ("计划日期", project_info.get("end_date") or "未设置")):
            line = QHBoxLayout()
            line.addWidget(label(caption, "TodayMuted"), 1)
            property_value = label(value, "ProjectPropertyValue")
            if caption == "状态":
                property_value.setObjectName("ProjectLifecycleBadge")
                property_value.setProperty("state", project.get("state", "unknown"))
            line.addWidget(property_value, 2)
            self.properties_body.addLayout(line)
        milestone_items = milestones or []
        milestone_stats = milestone_snapshot(milestone_items)
        self.clear(self.milestones_body)
        self.milestones_body.addWidget(label(
            f"{milestone_stats['done']} / {milestone_stats['total']} 已完成 · {milestone_stats['progress']}%",
            "PlanSummaryItem"))
        if milestone_items:
            can_edit_milestones = project.get("state") not in {"archived", "unknown"}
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
                title_row.addWidget(name, 1)
                details.addLayout(title_row)
                detail_text = " · ".join(value for value in (item.get("status", ""), item.get("date", "")) if value)
                if detail_text: details.addWidget(label(detail_text, "ProjectRowMeta"))
                line.addLayout(details, 1)
                self.milestones_body.addLayout(line)
            self.milestones_body.addStretch(1)
        else:
            self.empty(self.milestones_body, "暂无里程碑，进入里程碑页维护。" if milestones_exists else "尚未设置里程碑。")
        self.clear(self.tasks_body)
        tasks = checklist["tasks"]
        self.tasks_title.setText(f"任务 · {len(tasks)}")
        self.can_edit_tasks = project.get("state") not in {"archived", "unknown"}
        self.tasks_card.has_tasks = bool(tasks)
        self._render_task_group(self.tasks_body, tasks)

        self.clear(self.documents_body)
        material_rows = project_documents or []
        documents = [{"source": "document", "identity": row["relative"], "name": row["name"],
                      "detail": "项目文件 · " + row["relative"]} for row in material_rows]
        self.materials = documents
        self.materials_title.setText(f"项目资料（{len(self.materials)}）")
        for material in self.materials[:3]:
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
            name = link(material["name"], lambda _=False, value=material: self.open_material(value))
            name.setObjectName("ProjectMaterialName")
            name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            name.setToolTip(material["name"] + "\n" + material["detail"])
            content.addWidget(name)
            detail = label("Markdown 文档" if material["identity"].lower().endswith(".md") else "项目文件", "ProjectMaterialMeta")
            content.addWidget(detail)
            row_layout.addLayout(content, 1)
            open_button = link("打开 →", lambda _=False, value=material: self.open_material(value))
            row_layout.addWidget(open_button)
            self.documents_body.addWidget(row)
        if not self.materials:
            self.empty(self.documents_body, "暂无项目文件。进入“资料”页上传文件。")

        self.documents_body.addStretch(1)

        self.clear(self.activity_body)
        recent = snapshot["recent"]
        entries = re.findall(r"- \*\*(.*?)\*\*\s*\n\s*(.*?)(?=\n\s*- \*\*|\Z)", recent, re.S)
        if entries:
            for title, detail in entries[:2]:
                row = QVBoxLayout(); row.setSpacing(1)
                heading = PreviewLabel(title.strip(), "ProjectActivityTitle"); row.addWidget(heading)
                body = PreviewLabel(detail.strip(), "TodayMuted"); row.addWidget(body)
                row.setSpacing(5)
                row.setContentsMargins(0, 0, 0, 12)
                self.activity_body.addLayout(row)
        else:
            self.empty(self.activity_body, recent)
        agent_names = agents or []
        if agent_names:
            self.activity_body.addWidget(label("Agent · " + "、".join(agent_names), "TodayMuted"))
        self.activity_body.addStretch(1)
        self._arrange_cards()

    def _render_task_group(self, layout, tasks):
        if not tasks:
            view = label("暂无任务", "ProjectTaskEmpty")
            view.setWordWrap(True)
            layout.addWidget(view)
            layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            return
        for task in tasks[:3]:
            row = QHBoxLayout(); row.setSpacing(8)
            title = str(task.get("text") or task.get("title") or "（无标题任务）").strip()
            view = label(title, "ProjectTaskText")
            done = task.get("status") == "done" or task["done"]
            view.setProperty("done", bool(done))
            view.setWordWrap(True)
            view.setMinimumHeight(18)
            view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            view.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            view.setToolTip(title)
            content = QVBoxLayout(); content.setSpacing(2)
            content.addWidget(view)
            if done:
                completion_note = str(task.get("completion_note", "")).strip()
                if completion_note:
                    compact_note = completion_note.replace("\n", " · ")
                    if len(compact_note) > 220:
                        compact_note = compact_note[:217].rstrip() + "…"
                    record = label("完成记录：" + compact_note, "TodayMuted")
                    record.setWordWrap(True)
                    record.setToolTip(completion_note)
                    content.addWidget(record)
            if task.get("due_date"):
                content.addWidget(label(task["due_date"], "TodayMuted"))
            row.addLayout(content, 1)
            row.setAlignment(content, Qt.AlignmentFlag.AlignTop)
            check = QCheckBox()
            check.setChecked(bool(task["done"]))
            check.setEnabled(bool(task.get("task_id")))
            check.setToolTip("修改任务完成状态" if task.get("task_id") else "请先导入旧任务")
            if not getattr(self, "can_edit_tasks", False):
                check.setEnabled(False)
                check.setToolTip("项目只读，请先重新启用或检查项目状态。")
            if task.get("task_id") and check.isEnabled():
                check.toggled.connect(lambda checked, identity=task["task_id"]: self.toggle_task(identity, checked))
            row.insertWidget(0, check, 0, Qt.AlignmentFlag.AlignTop)
            layout.addLayout(row)
        layout.addStretch(1)
