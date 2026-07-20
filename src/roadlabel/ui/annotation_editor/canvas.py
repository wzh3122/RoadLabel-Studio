"""Optional PySide6 graphics canvas.

The module remains importable without PySide6 so geometry and command tests can
run in headless module workspaces. The application dependency is owned by the
integration project configuration.
"""

from __future__ import annotations

try:
    from PySide6.QtCore import QPointF, QRectF, Qt, Signal
    from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QPixmap, QShortcut
    from PySide6.QtWidgets import (
        QGraphicsItem, QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem,
        QGraphicsView, QStyleOptionGraphicsItem, QVBoxLayout, QWidget,
    )
except ImportError:  # pragma: no cover - exercised in environments that install Qt
    PYSIDE6_AVAILABLE = False

    class AnnotationEditorWidget:  # type: ignore[no-redef]
        def __init__(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("PySide6 is required to construct AnnotationEditorWidget")
else:
    PYSIDE6_AVAILABLE = True

    class BBoxGraphicsItem(QGraphicsRectItem):
        """Selectable, movable box with cosmetic pen and fixed-size handles."""

        HANDLE_SIZE = 8.0

        def __init__(self, annotation_id: str, rect: QRectF, color: QColor, label: str = "", *, risk: bool = False, locked: bool = False) -> None:
            super().__init__(rect)
            self.annotation_id = annotation_id
            self.risk = risk
            self.locked = locked
            self._active_handle: str | None = None
            self._press_pos = QPointF()
            self._press_rect = QRectF()
            self.setPen(QPen(color, 2.0))
            self.pen().setCosmetic(True)
            self.setFlag(self.GraphicsItemFlag.ItemIsSelectable, True)
            self.setFlag(self.GraphicsItemFlag.ItemIsMovable, not locked)
            self.setZValue(1.0)
            self.label_item = QGraphicsSimpleTextItem(label, self)
            self.label_item.setFlag(self.GraphicsItemFlag.ItemIgnoresTransformations, True)
            self.label_item.setBrush(color)
            self.label_item.setPos(rect.topLeft())

        def _screen_scale(self) -> float:
            views = self.scene().views() if self.scene() else []
            return max(views[0].transform().m11(), 1e-6) if views else 1.0

        def _handles(self) -> dict[str, QRectF]:
            rect, size = self.rect(), self.HANDLE_SIZE / self._screen_scale()
            half = size / 2
            points = {
                "nw": rect.topLeft(), "n": QPointF(rect.center().x(), rect.top()), "ne": rect.topRight(),
                "e": QPointF(rect.right(), rect.center().y()), "se": rect.bottomRight(),
                "s": QPointF(rect.center().x(), rect.bottom()), "sw": rect.bottomLeft(),
                "w": QPointF(rect.left(), rect.center().y()),
            }
            return {name: QRectF(point.x() - half, point.y() - half, size, size) for name, point in points.items()}

        def boundingRect(self) -> QRectF:
            margin = self.HANDLE_SIZE / self._screen_scale()
            return super().boundingRect().adjusted(-margin, -margin, margin, margin)

        def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
            super().paint(painter, option, widget)
            if self.isSelected() and not self.locked:
                painter.save()
                painter.setPen(QPen(self.pen().color(), 1))
                painter.setBrush(self.pen().color())
                for handle in self._handles().values(): painter.drawRect(handle)
                painter.restore()

        def mousePressEvent(self, event: object) -> None:
            if not self.locked:
                for name, handle in self._handles().items():
                    if handle.contains(event.pos()):
                        self._active_handle, self._press_pos, self._press_rect = name, event.pos(), QRectF(self.rect())
                        event.accept(); return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event: object) -> None:
            if self._active_handle:
                delta, rect, name = event.pos() - self._press_pos, QRectF(self._press_rect), self._active_handle
                if "w" in name: rect.setLeft(min(rect.right() - 1, rect.left() + delta.x()))
                if "e" in name: rect.setRight(max(rect.left() + 1, rect.right() + delta.x()))
                if "n" in name: rect.setTop(min(rect.bottom() - 1, rect.top() + delta.y()))
                if "s" in name: rect.setBottom(max(rect.top() + 1, rect.bottom() + delta.y()))
                self.prepareGeometryChange(); self.setRect(rect); self.label_item.setPos(rect.topLeft()); event.accept(); return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event: object) -> None:
            if self._active_handle:
                self._active_handle = None; event.accept(); return
            super().mouseReleaseEvent(event)

        def set_label_visible(self, visible: bool) -> None: self.label_item.setVisible(visible)

        def itemChange(self, change: QGraphicsRectItem.GraphicsItemChange, value: object) -> object:
            if change == self.GraphicsItemChange.ItemSelectedHasChanged:
                self.setZValue(1000.0 if bool(value) else 1.0)
            return super().itemChange(change, value)

    class AnnotationScene(QGraphicsScene):
        boxCreated = Signal(QRectF)

        def __init__(self) -> None:
            super().__init__()
            self.draw_mode = False
            self._origin: QPointF | None = None
            self._draft: QGraphicsRectItem | None = None

        def mousePressEvent(self, event: object) -> None:
            if self.draw_mode and event.button() == Qt.MouseButton.LeftButton:
                self._origin = event.scenePos()
                self._draft = self.addRect(QRectF(self._origin, self._origin), QPen(QColor("yellow"), 1))
                event.accept(); return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event: object) -> None:
            if self._origin is not None and self._draft is not None:
                self._draft.setRect(QRectF(self._origin, event.scenePos()).normalized()); event.accept(); return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event: object) -> None:
            if self._origin is not None and self._draft is not None:
                rect = self._draft.rect(); self.removeItem(self._draft)
                self._origin = self._draft = None
                if rect.width() >= 1 and rect.height() >= 1: self.boxCreated.emit(rect)
                event.accept(); return
            super().mouseReleaseEvent(event)

    class ImageCanvasView(QGraphicsView):
        MIN_SCALE, MAX_SCALE = 0.05, 32.0

        def __init__(self, scene: AnnotationScene) -> None:
            super().__init__(scene)
            self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            self.setTransformationAnchor(self.ViewportAnchor.AnchorUnderMouse)
            self.setDragMode(self.DragMode.RubberBandDrag)
            self._space = False

        def wheelEvent(self, event: object) -> None:
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            current = self.transform().m11()
            target = min(max(current * factor, self.MIN_SCALE), self.MAX_SCALE)
            self.scale(target / current, target / current)

        def keyPressEvent(self, event: object) -> None:
            if event.key() == Qt.Key.Key_Space:
                self._space = True; self.setDragMode(self.DragMode.ScrollHandDrag); event.accept(); return
            if event.key() == Qt.Key.Key_W:
                self.scene().draw_mode = True; event.accept(); return
            if event.key() == Qt.Key.Key_Escape:
                self.scene().draw_mode = False; self.scene().clearSelection(); event.accept(); return
            super().keyPressEvent(event)

        def keyReleaseEvent(self, event: object) -> None:
            if event.key() == Qt.Key.Key_Space:
                self._space = False; self.setDragMode(self.DragMode.RubberBandDrag); event.accept(); return
            super().keyReleaseEvent(event)

        def mousePressEvent(self, event: object) -> None:
            if event.button() == Qt.MouseButton.MiddleButton:
                self.setDragMode(self.DragMode.ScrollHandDrag)
                synthetic = type(event)(event.type(), event.position(), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, event.modifiers())
                super().mousePressEvent(synthetic); return
            super().mousePressEvent(event)

        def fit_image(self) -> None: self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        def actual_size(self) -> None: self.resetTransform()
        def fit_width(self) -> None:
            rect = self.scene().sceneRect()
            if rect.width() > 0:
                self.resetTransform(); factor = self.viewport().width() / rect.width(); self.scale(factor, factor)

    class AnnotationEditorWidget(QWidget):
        boxCreated = Signal(QRectF)
        deleteRequested = Signal(list)
        copyRequested = Signal(list)
        pasteRequested = Signal()

        def __init__(self, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            self.scene = AnnotationScene()
            self.view = ImageCanvasView(self.scene)
            layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0); layout.addWidget(self.view)
            self.scene.boxCreated.connect(self.boxCreated)
            QShortcut(QKeySequence.Delete, self, activated=self.delete_selected)
            QShortcut(QKeySequence.Copy, self, activated=self.copy_selected)
            QShortcut(QKeySequence.Paste, self, activated=lambda: self.pasteRequested.emit())

        def set_image(self, pixmap: QPixmap) -> None:
            self.scene.clear(); self.scene.addPixmap(pixmap); self.scene.setSceneRect(QRectF(pixmap.rect())); self.view.fit_image()

        def add_box(self, annotation_id: str, rect: QRectF, color: QColor = QColor("#00d084"), label: str = "", *, risk: bool = False, locked: bool = False) -> BBoxGraphicsItem:
            item = BBoxGraphicsItem(annotation_id, rect, color, label, risk=risk, locked=locked); self.scene.addItem(item); return item

        def delete_selected(self) -> None:
            self.deleteRequested.emit(self._selected_box_ids())

        def copy_selected(self) -> None: self.copyRequested.emit(self._selected_box_ids())

        def _selected_box_ids(self) -> list[str]:
            return [item.annotation_id for item in self.scene.selectedItems() if isinstance(item, BBoxGraphicsItem)]

        def set_boxes_visible(self, visible: bool) -> None:
            for item in self.scene.items():
                if isinstance(item, BBoxGraphicsItem): item.setVisible(visible)

        def set_labels_visible(self, visible: bool) -> None:
            for item in self.scene.items():
                if isinstance(item, BBoxGraphicsItem): item.set_label_visible(visible)

        def set_risks_visible(self, visible: bool) -> None:
            for item in self.scene.items():
                if isinstance(item, BBoxGraphicsItem) and item.risk: item.setVisible(visible)

        def set_locked_visible(self, visible: bool) -> None:
            for item in self.scene.items():
                if isinstance(item, BBoxGraphicsItem) and item.locked: item.setVisible(visible)
