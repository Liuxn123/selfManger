"""Drag handles move series through the service; Qt never removes row widgets."""
from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtGui import QDrag, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QApplication, QLabel, QListWidget


MIME_TYPE = "application/x-selfmanger-recurring-series"


class RecurringDragHandle(QLabel):
    def __init__(self, listing, identity):
        super().__init__()
        self.listing, self.identity = listing, identity
        self.origin = None
        self.setToolTip("按住拖动，调整周期计划顺序（自动保存）")
        self.setAccessibleName("拖动调整周期计划顺序")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFixedWidth(24)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        color = self.palette().text().color()
        color.setAlpha(150)
        painter.setBrush(color)
        for x in (8, 14):
            for offset in (-7, -1, 5):
                painter.drawEllipse(x, self.height() // 2 + offset, 3, 3)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self.origin is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.position().toPoint() - self.origin).manhattanLength() >= QApplication.startDragDistance()):
            self.origin = None
            mime = QMimeData()
            mime.setData(MIME_TYPE, self.identity.encode("utf-8"))
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.setPixmap(self.parentWidget().grab())
            drag.exec(Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(event)


class RecurringList(QListWidget):
    seriesMoved = Signal(str, str, bool)

    def __init__(self):
        super().__init__()
        self.reordering_enabled = False
        self.drop_line = None
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(True)

    def accepts(self, event):
        source = event.source()
        return (self.reordering_enabled and self.isEnabled()
                and isinstance(source, RecurringDragHandle) and source.listing is self
                and event.mimeData().hasFormat(MIME_TYPE))

    def dragEnterEvent(self, event):
        if self.accepts(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self.accepts(event):
            item = self.itemAt(event.position().toPoint())
            row = item.data(Qt.ItemDataRole.UserRole) if item else None
            self.drop_line = None
            if row and row.get("repeat"):
                rect = self.visualItemRect(item)
                self.drop_line = rect.bottom() if event.position().y() > rect.center().y() else rect.top()
            self.viewport().update()
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.drop_line = None
        self.viewport().update()
        event.accept()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.drop_line is not None:
            painter = QPainter(self.viewport())
            painter.setPen(QPen(self.palette().highlight().color(), 3))
            painter.drawLine(8, self.drop_line, self.viewport().width() - 8, self.drop_line)
            painter.end()

    def dropEvent(self, event):
        self.drop_line = None
        self.viewport().update()
        if not self.accepts(event):
            event.ignore()
            return
        position = event.position().toPoint()
        item = self.itemAt(position)
        row = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not row or not row.get("repeat"):
            event.ignore()
            return
        source = bytes(event.mimeData().data(MIME_TYPE)).decode("utf-8")
        after = position.y() > self.visualItemRect(item).center().y()
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        if source != row["id"]:
            self.seriesMoved.emit(source, row["id"], after)
