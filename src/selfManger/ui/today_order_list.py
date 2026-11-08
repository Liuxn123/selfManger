"""Drag pending actions by their painted grip; never move Qt items optimistically."""
from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtGui import QDrag, QPainter, QPen
from PySide6.QtWidgets import QApplication, QAbstractItemView

from .today_widgets import TodayList, ROW_DATA


MIME_TYPE = "application/x-selfmanger-today-action"


class TodayOrderList(TodayList):
    actionMoved = Signal(str, str, bool)

    def __init__(self):
        super().__init__("task")
        self.reordering_enabled = True
        self.origin = None
        self.drag_identity = None
        self.drop_line = None
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(False)

    def mousePressEvent(self, event):
        row = self.itemAt(event.position().toPoint())
        data = row.data(ROW_DATA) if row else None
        if (event.button() == Qt.MouseButton.LeftButton and event.position().x() < 25
                and data and not data.get("done")):
            self.origin = event.position().toPoint()
            self.drag_identity = data["planned_task_id"]
            event.accept()
            return
        self.origin = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self.origin is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.position().toPoint() - self.origin).manhattanLength() >= QApplication.startDragDistance()):
            self.origin = None
            mime = QMimeData()
            mime.setData(MIME_TYPE, self.drag_identity.encode("utf-8"))
            drag = QDrag(self)
            drag.setMimeData(mime)
            item = next((self.item(i) for i in range(self.count())
                         if (self.item(i).data(ROW_DATA) or {}).get("planned_task_id") == self.drag_identity), None)
            if item:
                drag.setPixmap(self.viewport().grab(self.visualItemRect(item)))
            drag.exec(Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.origin is not None:
            self.origin = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def accepts(self, event):
        return self.isEnabled() and event.source() is self and event.mimeData().hasFormat(MIME_TYPE)

    def dragEnterEvent(self, event):
        event.acceptProposedAction() if self.accepts(event) else event.ignore()

    def dragMoveEvent(self, event):
        if not self.accepts(event):
            event.ignore()
            return
        super().dragMoveEvent(event)
        item = self.itemAt(event.position().toPoint())
        rect = self.visualItemRect(item) if item else None
        self.drop_line = (rect.bottom() if event.position().y() > rect.center().y() else rect.top()) if rect else None
        self.viewport().update()
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.drop_line = None
        self.viewport().update()
        event.accept()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.drop_line is not None:
            painter = QPainter(self.viewport())
            painter.setPen(QPen(self.palette().highlight().color(), 3))
            painter.drawLine(4, self.drop_line, self.viewport().width() - 4, self.drop_line)
            painter.end()

    def dropEvent(self, event):
        self.drop_line = None
        self.viewport().update()
        item = self.itemAt(event.position().toPoint())
        data = item.data(ROW_DATA) if item else None
        if not self.accepts(event) or not data or data.get("done"):
            event.ignore()
            return
        source = bytes(event.mimeData().data(MIME_TYPE)).decode("utf-8")
        target = data["planned_task_id"]
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        if source != target:
            self.actionMoved.emit(source, target, event.position().y() > self.visualItemRect(item).center().y())
