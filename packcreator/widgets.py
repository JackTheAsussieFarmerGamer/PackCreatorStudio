"""Small reusable widgets so the page code stays readable."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


def label(text: str, role: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setProperty("role", role)
    widget.setWordWrap(wrap)
    return widget


def restyle(widget: QWidget) -> None:
    """Re-evaluate the stylesheet after a dynamic property changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class Card(QFrame):
    """A titled panel. Add content with `card.body.addWidget(...)`."""

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 18)
        outer.setSpacing(12)

        self.title = label(title, "cardTitle")
        outer.addWidget(self.title)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(10)
        outer.addLayout(self.body)


class DropZone(QFrame):
    """The dashed area at the top of the build page; shows the pack once loaded."""

    dropped = Signal(str)
    browse_file = Signal()
    browse_folder = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("dropzone")
        self.setAcceptDrops(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(4)
        layout.setAlignment(Qt.AlignCenter)

        self.headline = label("", "value", wrap=True)
        self.hint = label("", "hint", wrap=True)
        for line in (self.headline, self.hint):
            line.setAlignment(Qt.AlignCenter)
            # Pack names come from the pack; never interpret them as HTML.
            line.setTextFormat(Qt.PlainText)
            layout.addWidget(line)
        self.reset()

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        pick_file = QPushButton("Choose file")
        pick_file.clicked.connect(self.browse_file.emit)
        pick_folder = QPushButton("Choose folder")
        pick_folder.clicked.connect(self.browse_folder.emit)
        buttons.addWidget(pick_file)
        buttons.addWidget(pick_folder)
        buttons.addStretch()
        layout.addSpacing(6)
        layout.addLayout(buttons)

        self.buttons = (pick_file, pick_folder)

    def reset(self) -> None:
        self.headline.setText("Drop a modpack here")
        self.hint.setText(".mrpack, .mcpack, .zip, or a pack folder")

    def show_pack(self, name: str, details: str) -> None:
        self.headline.setText(name)
        self.hint.setText(details)

    def _set_hot(self, hot: bool) -> None:
        self.setProperty("hot", hot)
        restyle(self)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_hot(True)

    def dragLeaveEvent(self, event):
        self._set_hot(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_hot(False)
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                self.dropped.emit(path)
                break
        event.acceptProposedAction()


class OptionRow(QWidget):
    """A checkbox with an explanation underneath, instead of a tooltip."""

    def __init__(self, key: str, title: str, description: str, checked: bool = False,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        self.checkbox = QCheckBox(title)
        self.checkbox.setChecked(checked)
        layout.addWidget(self.checkbox)

        note = label(description, "hint", wrap=True)
        note.setContentsMargins(26, 0, 0, 0)
        layout.addWidget(note)

        self._note = note

    def isChecked(self) -> bool:
        return self.checkbox.isChecked()

    def setChecked(self, value: bool) -> None:
        self.checkbox.setChecked(bool(value))

    def setEnabled(self, value: bool) -> None:
        super().setEnabled(value)
        self.checkbox.setEnabled(value)


class PathRow(QWidget):
    """A labelled line edit with one or two browse buttons."""

    changed = Signal(str)

    def __init__(self, placeholder: str, buttons, parent: QWidget | None = None):
        super().__init__(parent)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        self.edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.edit.editingFinished.connect(lambda: self.changed.emit(self.text()))
        layout.addWidget(self.edit, 1)

        self.buttons = []
        for caption, handler in buttons:
            button = QPushButton(caption)
            button.clicked.connect(handler)
            layout.addWidget(button)
            self.buttons.append(button)

    def text(self) -> str:
        return self.edit.text().strip()

    def setText(self, value: str) -> None:
        self.edit.setText(value)

    def setEnabled(self, value: bool) -> None:
        super().setEnabled(value)
        self.edit.setEnabled(value)
        for button in self.buttons:
            button.setEnabled(value)
