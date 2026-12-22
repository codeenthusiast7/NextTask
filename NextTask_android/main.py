from shiboken6 import isValid
from pathlib import Path
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QDialog,
    QPushButton, QLabel, QLineEdit, QTextEdit, QTreeView, QScrollArea,
    QMessageBox, QSplitter, QFrame, QSizePolicy, QAbstractItemView, QToolBar, QToolButton,
    QMenu, QListWidget, QListWidgetItem, QSlider,
    QInputDialog
)
from PySide6.QtGui import (
    QFont, QColor, QTextCursor, QTextCharFormat, QStandardItemModel,
    QStandardItem, QIcon, QBrush, QPixmap, QPainter
)
from PySide6.QtCore import (
    Qt, QItemSelectionModel, QSortFilterProxyModel, QObject, Signal, QSettings, 
    QStandardPaths, QTimer
)
import shutil
import sys
import sqlite3
import random
import re
from string import ascii_lowercase
from datetime import date, datetime
from fractions import Fraction
from math import lcm
from PySide6.QtSvg import QSvgRenderer
import resources_rc
import csv
import json
from jnius import autoclass
import base64
import io
import filecmp

mime_types = {
    "txt": "text/plain",
    "csv": "text/csv",
    "json": "application/json",
    "pdf": "application/pdf",
    "zip": "application/zip",
    "all": "*/*",
}

default_fg = "#000000"
inactive_fg = "#505050"

data_dir = Path(
    QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppLocalDataLocation
    )
)

data_dir.mkdir(parents=True, exist_ok=True)

notes_url = data_dir / 'Notes'
notes_url.mkdir(exist_ok=True)

tasks_db = data_dir / "tasks.db"
completed_db = data_dir / "completed.db"

icon_folder_dir = ":/resources/icons/folder.svg"

default_rizer = "Random [1-1000]"

fmt = QTextCharFormat()
fmt.setForeground(QColor("blue"))
default_fmt = QTextCharFormat()
default_fmt.setForeground(QColor("black"))

# \s includes \n
patterns = [r"^\s*(?P<target>[^,\s](?:[^,\n]*[^,\s])?)\s*$",
            r"^\s*(?P<target>\d+)\s*$",
            r"^\s*(?P<target>0|1)\s*$",
            re.compile(
            r"""
            (?P<match>
                (?P<name>
                    [^,\[\s]
                    (?:[^,\n\[]*[^,\[\s])?
                )
                (?:
                    \s*\[\s*
                    (?P<num_lo>\d+)
                    \s*-\s*
                    (?P<num_hi>\d+)
                    \s*\]
                    |
                    \s*\[\s*
                    (?P<str_lo>[a-zA-Z]+)
                    \s*-\s*
                    (?P<str_hi>[a-zA-Z]+)
                    \s*\]
                    |
                    \s*\[\s*
                    (?P<choices>
                        [^,\]\s]
                        (?:[^,\n\]]*[^,\]\s])?
                        (?:
                            \s*,\s*
                            [^,\]\s]
                            (?:[^,\n\]]*[^,\]\s])?
                        )*
                    )
                    \s*\]
                )
            )
            """,
            re.VERBOSE,
            )
            ]
pattern_duplic_name = r"^.+\((?P<num_dupe>\d+)\)$"
pattern_sample = r"\s*(?P<name>[^,\/\s](?:[^,\n\/]*[^,\/\s])?)\s*(?:\/\s*(?P<weight>\d+))*"
pattern_current_task = r"(?P<full_task>(?P<name>[^,\s](?:[^,\n]*[^,\s])?)(?:\s*,\s*(?P<task>[^\n]+)*)?)"

expl = ["Name: Characters other than '.' and ','.",
        "Weights: Any integer.\n\tEqual weights = equal propability to be picked.",
        "On/Off: 0 or 1.\n\t0 to exclude and 1 to include in the randomizer.",
        f"Randomizer pattern examples:\n\tWIP"]
helptext = f"""
Patterns:   {expl[0]}
            {expl[1]}
            {expl[2]}
            {expl[3]}
"""

bt_style_tabs = """
    QPushButton {
        background-color: #9C6F6F;
        color: %s;
    }
    QPushButton:hover {
        background-color: #8b5f5f;
    }
"""

settings = QSettings("NextTask", "NextTask")


def copy_file(source, destination):
    source = Path(source)
    destination = Path(destination)

    if destination.is_dir():
        destination = destination / source.name

    destination.parent.mkdir(parents=True, exist_ok=True)

    with source.open("rb") as src:
        with destination.open("wb") as dst:
            while chunk := src.read(1024 * 1024):
                dst.write(chunk)

    return destination


def copy_directory(source, destination):
    source = Path(source)
    destination = Path(destination)

    if not source.is_dir():
        raise NotADirectoryError(source)

    destination.mkdir(parents=True, exist_ok=True)

    for item in source.iterdir():
        target = destination / item.name

        if item.is_dir():
            copy_directory(item, target)
        elif item.is_file():
            copy_file(item, target)

    return destination


_folder_icon = None


def folder_icon():
    """Draw the SVG ourselves, so Qt's SVG plugins are not needed."""
    global _folder_icon

    if _folder_icon is None:
        renderer = QSvgRenderer(icon_folder_dir)

        if not renderer.isValid():
            print(f"Cannot load icon: {icon_folder_dir}", file=sys.stderr)
            style = QApplication.style()
            return style.standardIcon(style.StandardPixmap.SP_DirIcon)

        renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        pixmap = QPixmap(128, 128)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()

        _folder_icon = QIcon(pixmap)

    return _folder_icon


def delete_folder(folder):
    """Permanently delete a task's Notes folder, if it has one."""
    folder = Path(folder)

    if folder.is_dir():
        shutil.rmtree(folder)


def update_row_pos():
    if w.movedRows:
        conn = sqlite3.connect(tasks_db)
        c = conn.cursor()
        c.execute('SELECT rowid, * FROM tasks')
        tasks = c.fetchall()
        for task in tasks:
            for row in range(w.tree_model.rowCount()):
                iid = w.tree_model.item(row, 0).data(Qt.ItemDataRole.UserRole)
                if task[0] != iid:
                    continue
                row_pos = int(w.tree_model.item(row, 0).text())
                if task[1] == row_pos:
                    break
                command = "UPDATE tasks SET row_pos = :row_pos WHERE rowid = :rowid"
                c.execute(command, 
                          {
                            'row_pos': row_pos,
                            'rowid': task[0]
                          })
                break
        conn.commit()
        conn.close()

        w.movedRows = False


def numerate(model):
    for row in range(model.rowCount()):
        item = model.item(row, 0)

        if item.text() != str(row + 1):
            item.setText(str(row + 1))
            item.setData(row + 1, Qt.ItemDataRole.UserRole + 1)

    if not w.movedRows:
        w.movedRows = True


def addup(chars):
    s = 0
    t = 1
    for ch in chars.lower()[::-1]:
        s += (ord(ch) - 96) * t
        t *= 26
    return s


def strup(ns):
    if ns <= 0:
        return ''
    s = 'a'
    e = 0
    while ns // 26 ** (e + 1) > 0:
        e += 1
        s += 'a'
    for i in range(e + 1):
        s = s[:i] + ascii_lowercase[ns // 26 ** (e - i) - 1] + s[i + 1:]
        ns = ns % 26 ** (e - i)
    return s


def focus_lbl(_, lbl):
    widgets = lbl.parentWidget().findChildren(
        QWidget,
        options=Qt.FindChildOption.FindDirectChildrenOnly
    )
    entry = widgets[widgets.index(lbl) + 1]
    if entry not in w.focused:
        lbl.setStyleSheet("background-color: gray;")
        w.focused.append(entry)
    else:
        lbl.setStyleSheet("background-color: #D3D3D3;")
        w.focused.remove(entry)


_picker_timer = None
_picker_activity = autoclass(
    "org.nexttask.nexttask.NextTaskActivity"
)


def _launch_android_picker(parent, method, callback, *args):
    global _picker_timer

    if _picker_timer is not None:
        _picker_timer.stop()

    _picker_activity.clearPendingResult()

    timer = QTimer(parent)
    timer.setInterval(200)

    def check_result():
        global _picker_timer

        result = _picker_activity.consumePendingResult()

        if result is None:
            return

        timer.stop()
        _picker_timer = None

        callback(json.loads(str(result)))

    timer.timeout.connect(check_result)

    _picker_timer = timer
    timer.start()

    getattr(_picker_activity, method)(*args)


def handle_picker_result(result):
    if not result.get("ok"):
        if not result.get("cancelled"):
            print("Picker error:", result.get("error"), file=sys.stderr)
        return None

    if result["kind"] == "files":
        paths = [Path(p) for p in result["paths"]]
        return paths[0] if len(paths) == 1 else paths

    if result["kind"] == "folder":
        return Path(result["path"])


def open_files(parent, callback, filter=None):
    mime_type = mime_types.get(filter, "*/*")

    _launch_android_picker(
        parent,
        "launchFiles",
        lambda result: callback(handle_picker_result(result)),
        mime_type
    )


def open_folder(parent, callback):
    _launch_android_picker(
        parent,
        "launchFolder",
        lambda result: callback(handle_picker_result(result))
    )


def save_file(parent, data, callback, filter=None, filename="export.txt"):
    mime_type = mime_types.get(filter, "*/*")

    if isinstance(data, str):
        data = data.encode("utf-8")

    if not isinstance(data, bytes):
        raise TypeError("data must be str or bytes")

    def handle_result(result):
        if not result.get("ok"):
            callback(result)
            return

        try:
            encoded = base64.b64encode(data).decode("ascii")

            _picker_activity.writeToUri(
                result["url"],
                encoded
            )

            callback({
                "ok": True,
                "saved": True,
                "url": result["url"]
            })

        except Exception as e:
            callback({
                "ok": False,
                "saved": False,
                "error": str(e)
            })

    _launch_android_picker(
        parent,
        "launchSaveFile",
        handle_result,
        mime_type,
        filename
    )

def export_folder(parent, source, callback):
    def folder_picked(result):
        if not result.get("ok"):
            callback(result)
            return

        # Copies in the background; the same polling picks up the result
        _launch_android_picker(
            parent, "copyFolderToTree", callback, result["url"], str(source)
        )

    _launch_android_picker(parent, "launchExportFolder", folder_picked)

def folder_diff(original, imported):
    """Compare two folders by relative file names and contents."""
    def files(folder):
        # a missing folder just gives an empty dict
        return {p.relative_to(folder).as_posix(): p
                for p in folder.rglob("*") if p.is_file()}

    a, b = files(original), files(imported)

    return {
        "Only in original": sorted(a.keys() - b.keys()),
        "Only in imported": sorted(b.keys() - a.keys()),
        "Different content": sorted(
            name for name in a.keys() & b.keys()
            if not filecmp.cmp(a[name], b[name], shallow=False)
        ),
    }


class ErrorRedirector(QObject):
    text_written = Signal(str)

    def __init__(self, original_stderr):
        super().__init__()
        self.original_stderr = original_stderr

    def write(self, text):
        self.original_stderr.write(text)
        self.original_stderr.flush()
        self.text_written.emit(text)

    def flush(self):
        self.original_stderr.flush()


class TaskSortModel(QSortFilterProxyModel):
    def lessThan(self, left, right):
        if left.column() == 0:
            return left.data(Qt.ItemDataRole.UserRole + 1) < right.data(
                Qt.ItemDataRole.UserRole + 1
            )

        return super().lessThan(left, right)


class TreeView(QTreeView):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            w.click_press(self.indexAt(event.position().toPoint()))

        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            w.click_release()

        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            w.escape()
        elif event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_A:
            w.select_all()

        if event.key() == Qt.Key.Key_Up or event.key() == Qt.Key.Key_Down:
            w.active_task = w.tree.currentIndex().row() - 1
            w.select_task()
            
        super().keyPressEvent(event)


class TreeViewCompleted(QTreeView):
    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            w.escape()
        elif event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_A:
            w.select_all()
            
        super().keyPressEvent(event)


class ClickableLabel(QLabel):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            focus_lbl(event, self)

        super().mousePressEvent(event)


class NextTask(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Next Task')
        self.memory = None
        # self.memory[0] = task name
        # self.memory[1] = matches, match object
        # self.memory[2] = randomizer indices

        self.mem_output = [] # only the results of output, not the names
        self.mem_index = 0
        self.active_task = None
        self.last_completed_task = None
        self.total_score = 0
        self.focused = []
        self.held = []
        self.movedRows = False
        self.doubleClicked = False
        self.ewm_rows = []
        self.ewm_chances = []
        self.ewm_all_rows = []

        central = QWidget()

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Menu
        toolbar = QToolBar("Main Toolbar", self)
        toolbar.setMovable(False)
        toolbar.setFloatable(False)

        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)

        menu_button = QToolButton()
        menu_button.setText("⋮")
        menu_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )

        menu = QMenu(menu_button)

        # Add your existing actions
        menu.addAction("Import tasks", lambda: self.import_tasks(tasks_db))
        menu.addAction("Export tasks", lambda: self.export_tasks(self.tree))
        menu.addSeparator()
        menu.addAction("Import completed tasks", lambda: self.import_tasks(completed_db))
        menu.addAction("Export completed tasks", lambda: self.export_tasks(self.tree_completed))
        menu.addSeparator()
        menu.addAction("Find weights based on chance", self.show_hide_ewm)
        menu.addSeparator()
        menu.addAction("Help", lambda: QMessageBox.information(self, 'Help', helptext))
        menu.addSeparator()
        menu.addAction("Exit", self.network)
        
        menu_button.setMenu(menu)

        toolbar.addWidget(menu_button)
        toolbar.setStyleSheet("""
            QToolBar {
                background-color: #252525;
                border: none;
                spacing: 10px;
                padding: 5px;
            }

            QToolButton {
                color: white;
                font-size: 26px;
                border: none;
                padding: 5px 12px;
            }

            QToolButton::menu-indicator {
                image: none;
            }

            QMenu {
                background-color: #303030;
                color: white;
                border: 1px solid #555;
                padding: 5px;
            }

            QMenu::item {
                padding: 12px 25px;
            }

            QMenu::item:selected {
                background-color: #505050;
            }
        """)

        # Create the scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        # Layout for all your GUI elements
        self.main_layout = QVBoxLayout(central)

        # Put central inside scroll area
        scroll.setWidget(central)

        # Set scroll area as central widget
        self.setCentralWidget(scroll)

        # Top bar
        top_bar_widget = QWidget()
        main_layout.addWidget(top_bar_widget)
        top_bar_widget.setStyleSheet("background-color: rosybrown;")
        top_bar_widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        top_bar = QHBoxLayout(top_bar_widget)
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(0)

        self.lbl_score = QLabel()
        self.update_today_label()
        top_bar.addWidget(self.lbl_score)
        self.lbl_score_all = QLabel("")
        top_bar.addWidget(self.lbl_score_all)

        # Reset the daily count if the app stays open past midnight
        day_timer = QTimer(self)
        day_timer.timeout.connect(self.update_today_label)
        day_timer.start(60_000)
        # Timers may be paused in the background, so also refresh on return
        QApplication.instance().applicationStateChanged.connect(
            lambda _: self.update_today_label()
        )


        def bt_call1():
            if f"color: {default_fg}" not in bt_tasks.styleSheet() and f"color: {default_fg}" not in bt_completed_tasks.styleSheet():
                bt_tasks.setStyleSheet(bt_style_tabs % default_fg)
                right_frame.show()
                self.tree.show()
            elif f"color: {default_fg}" in bt_tasks.styleSheet():
                bt_tasks.setStyleSheet(bt_style_tabs % inactive_fg)
                right_frame.hide()
                self.tree.hide()
            else:
                bt_completed_tasks.setStyleSheet(bt_style_tabs % inactive_fg)
                self.tree_completed.hide()
                bt_tasks.setStyleSheet(bt_style_tabs % default_fg)
                self.tree.show()

        def bt_call2():
            if f"color: {default_fg}" not in bt_tasks.styleSheet() and f"color: {default_fg}" not in bt_completed_tasks.styleSheet():
                bt_completed_tasks.setStyleSheet(bt_style_tabs % default_fg)
                right_frame.show()
                self.tree_completed.show()
            elif f"color: {default_fg}" in bt_completed_tasks.styleSheet():
                bt_completed_tasks.setStyleSheet(bt_style_tabs % inactive_fg)
                right_frame.hide()
                self.tree_completed.hide()
            else:
                bt_tasks.setStyleSheet(bt_style_tabs % inactive_fg)
                self.tree.hide()
                bt_completed_tasks.setStyleSheet(bt_style_tabs % default_fg)
                self.tree_completed.show()

        def toggle_edit_frames():
            visible = edit_frame_1.isVisible()

            edit_frame_1.setVisible(not visible)
            edit_frame_2.setVisible(not visible)

            if not visible:
                bt_edit.setStyleSheet("""
                    QPushButton {
                        color: "maroon";
                    }
                """)
            else:
                bt_edit.setStyleSheet("""
                    QPushButton {
                        color: "black";
                    }
                """)


        bt_tasks = QPushButton("Tasks Table")
        bt_tasks.setStyleSheet(bt_style_tabs % default_fg)

        bt_completed_tasks = QPushButton("Completed Tasks")
        bt_completed_tasks.setStyleSheet(bt_style_tabs % inactive_fg)

        top_bar.addWidget(bt_tasks)
        top_bar.addWidget(bt_completed_tasks)

        # Splitter area: left text, right tree + completed
        splitter = QSplitter(Qt.Horizontal)
        main_layout.addWidget(splitter)

        left_frame = QFrame(splitter)
        left_layout = QVBoxLayout(left_frame)

        # Edit_weights_menu
        self.frame_ewm = QFrame()
        self.frame_ewm.setWindowTitle("Edit weights menu")
        left_layout.addWidget(self.frame_ewm)

        layout_ewm = QGridLayout(self.frame_ewm)
        self.txt_ewm = QTextEdit()
        layout_ewm.addWidget(self.txt_ewm, 0, 0, 1, 2)
        self.txt_ewm.setReadOnly(True)
        self.txt_ewm.setLineWrapMode(QTextEdit.NoWrap)
        self.txt_ewm.setFont(QFont('TkFixedFont', 9))

        lbl_selection = QLabel("Select rows")
        lbl_chance = QLabel("Chance to pick (decimal)")
        layout_ewm.addWidget(lbl_selection, 1, 0) 
        layout_ewm.addWidget(lbl_chance, 1, 1) 

        self.qle_selection = QLineEdit()
        self.qle_chance = QLineEdit()
        layout_ewm.addWidget(self.qle_selection, 2, 0) 
        layout_ewm.addWidget(self.qle_chance, 2, 1)

        bt_ewm_add =  QPushButton("Add next selection")
        bt_ewm_clear =  QPushButton("Clear selections")
        layout_ewm.addWidget(bt_ewm_add, 3, 0)
        layout_ewm.addWidget(bt_ewm_clear, 3, 1)

        bt_ewm_calculate = QPushButton("Calculate")
        bt_ewm_close = QPushButton("Close")
        layout_ewm.addWidget(bt_ewm_calculate, 4, 0)
        layout_ewm.addWidget(bt_ewm_close, 4, 1)
        self.frame_ewm.hide()

        # self.txt_main
        self.txt_main = QTextEdit()
        error_redirector = ErrorRedirector(sys.stderr)
        error_redirector.text_written.connect(self.txt_main.insertPlainText)
        sys.stderr = error_redirector
        left_layout.addWidget(self.txt_main)
        self.txt_main.setReadOnly(False)
        self.txt_main.setAcceptRichText(False)
        self.txt_main.setLineWrapMode(QTextEdit.NoWrap)
        self.txt_main.setFont(QFont('TkFixedFont', 9))
        self.txt_main.setStyleSheet(
            "QTextEdit {"
            "background-color: black;"
            "color: MediumSeaGreen;"
            "border: 5px groove gray;"
            "selection-background-color: gray;"
            "selection-color: black;"
            "}"
            "QTextEdit QScrollBar:vertical {"
            "background: gray;"
            "width: 16px;"
            "margin: 0px;"
            "}"
            "QTextEdit QScrollBar::handle:vertical {"
            "background: dimgray;"
            "min-height: 24px;"            "}"
            "QTextEdit QScrollBar::handle:vertical:hover {"
            "background: lightgray;"
            "}"
            "QTextEdit QScrollBar:horizontal {"
            "background: gray;"
            "height: 16px;"
            "margin: 0px;"
            "}"
            "QTextEdit QScrollBar::handle:horizontal {"
            "background: dimgray;"
            "min-width: 24px;"            "}"
            "QTextEdit QScrollBar::handle:horizontal:hover {"
            "background: lightgray;"
            "}"
        )

        lbl_current_task = QLabel("Current task")
        lbl_current_task.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lbl_current_task.setFont(QFont("Helvetica", 12))
        qle_current_task = QLineEdit()
        qle_current_task.setStyleSheet("color: white;")

        left_layout.addWidget(lbl_current_task)
        left_layout.addWidget(qle_current_task)

        right_frame = QFrame(splitter)
        right_layout = QVBoxLayout(right_frame)

        self.tree_model = QStandardItemModel(0, 5)
        self.tree_model.setHorizontalHeaderLabels(["No.", "Name", "Weight", "On/Off", "Randomizer"])
        self.tree = TreeView()
        self.tree.setModel(self.tree_model)
        self.tree.setColumnWidth(0, 40)
        self.tree.setColumnWidth(1, 200)
        self.tree.setColumnWidth(2, 50)
        self.tree.setColumnWidth(3, 50)
        right_layout.addWidget(self.tree)
        self.proxy = TaskSortModel()
        self.proxy.setSourceModel(self.tree_model)
        self.tree.setModel(self.proxy)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setIndentation(0)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setEditTriggers(QTreeView.NoEditTriggers)

        self.tree_model_completed = QStandardItemModel(0, 4)
        self.tree_model_completed.setHorizontalHeaderLabels(["No.", "Name", "Task", "Keywords", "Files", "Date", "Difficulty", "Completitions"])
        self.tree_completed = TreeViewCompleted()
        self.tree_completed.setModel(self.tree_model_completed)
        self.tree_completed.setColumnWidth(0, 40)
        self.tree_completed.setColumnWidth(1, 200)
        right_layout.addWidget(self.tree_completed)
        self.proxy_completed = TaskSortModel()
        self.proxy_completed.setSourceModel(self.tree_model_completed)
        self.tree_completed.setModel(self.proxy_completed)
        self.tree_completed.setSortingEnabled(True)
        self.tree_completed.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.tree_completed.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree_completed.setIndentation(0)
        self.tree_completed.setAlternatingRowColors(True)
        self.tree_completed.setUniformRowHeights(True)
        self.tree_completed.setEditTriggers(QTreeView.NoEditTriggers)
        self.tree_completed.hide()

        for tree in (self.tree, self.tree_completed):
            tree.setStyleSheet("""
                QTreeView {
                    color: white;
                    background-color: #252525;
                    alternate-background-color: #303030;
                }
            """)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        # R output
        routput_frame = QFrame()
        routput_frame.setStyleSheet("background-color: #D3D3D3;")
        routput_frame.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Maximum
        )
        routput_layout = QGridLayout(routput_frame)
        routput_layout.setSpacing(0)
        routput_layout.setContentsMargins(0, 0, 0, 0)
        lblu_routput = QLabel("Randomizer output:   ")
        lblu_routput.setStyleSheet("background-color: #D3D3D3;")
        lblu_routput.setFont(QFont("Helvetica", 12))
        txt_routput = QTextEdit()
        txt_routput.setFixedHeight(30)
        txt_routput.setReadOnly(True)
        txt_routput.setFont(QFont("DejaVu Sans Mono", 12))
        txt_routput_cursor = txt_routput.textCursor()

        main_layout.addWidget(routput_frame)
        routput_layout.addWidget(lblu_routput, 0, 0)
        routput_layout.addWidget(txt_routput, 0, 1)

        lbl_index = QLabel('')
        lbl_index.setStyleSheet("background-color: #D3D3D3;")
        lbl_index.setFont(QFont("DejaVu Sans Mono", 12))
        bt_left = QPushButton("  <  ")
        bt_right = QPushButton("  >  ")
        bt_hold = QPushButton("Hold")

        routput_layout.addWidget(lbl_index, 1, 1)
        routput_layout.addWidget(bt_left, 0, 2)
        routput_layout.addWidget(bt_right, 0, 3)
        routput_layout.addWidget(bt_hold, 1, 2, 1, 2)

        # Mid section buttons
        mid_frame = QFrame()
        mid_frame.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Maximum
        )
        main_layout.addWidget(mid_frame)
        mid_layout = QHBoxLayout(mid_frame)
        mid_layout.setSpacing(0)
        mid_layout.setContentsMargins(0, 0, 0, 0)
        bt_rl = QPushButton('roll lower')
        bt_rd = QPushButton('roll different')
        bt_rt = QPushButton('roll task')
        bt_clear = QPushButton('clear text')
        bt_complete = QPushButton('complete')
        bt_edit = QPushButton('Edit')

        mid_layout.addWidget(bt_rl)
        mid_layout.addWidget(bt_rd)
        mid_layout.addWidget(bt_rt)
        mid_layout.addWidget(bt_clear)
        mid_layout.addWidget(bt_complete)
        mid_layout.addWidget(bt_edit)


        def handle_output(output):
            qle_current_task.setText(output)
            row_found = find_in_tree_completed(output)
            if row_found is not None:
                times_done = self.tree_model_completed.item(row_found, 7).text()
                output += f'\nTask (No. {self.tree_model_completed.item(row_found, 0).text()}) has already been completed {times_done} time'
                if times_done != '1':
                    output += 's'
            self.txt_main.append(output)
            settings.setValue("NextTask", output)

        def rl():
            if not self.memory:
                return rt()
            if not self.mem_output:
                return rd()
            output = self.memory[0]
            for k, match in enumerate(self.memory[1]):
                name = match.group("name")
                num_lo = match.group("num_lo")
                num_hi = match.group("num_hi")
                str_lo = match.group("str_lo")
                str_hi = match.group("str_hi")
                choices = match.group("choices")
                if k not in self.held:
                    if num_lo and num_hi:
                        low, high = int(num_lo), int(num_hi)
                        if self.mem_output[k] == low:
                            self.mem_output[k] = high + 1
                        self.mem_output[k] = random.randint(low, self.mem_output[k] - 1)
                    elif str_lo and str_hi:
                        if self.mem_output[k] == str_lo:
                            self.mem_output[k] = strup(addup(str_hi) + 1)
                        self.mem_output[k] = strup(random.randint(addup(str_lo), addup(self.mem_output[k]) - 1))
                    elif choices:
                        pass
                output += f", {name}: {self.mem_output[k]}"
            handle_output(output)

        def rd():
            if not self.memory:
                return rt()
            output = self.memory[0]
            same_task = True
            if not self.mem_output:
                self.mem_output = [0] * sum(1 for _ in self.memory[1])
                same_task = False
            for k, match in enumerate(self.memory[1]):
                name = match.group("name")
                num_lo = match.group("num_lo")
                num_hi = match.group("num_hi")
                str_lo = match.group("str_lo")
                str_hi = match.group("str_hi")
                choices = match.group("choices")
                if k not in self.held:
                    if num_lo and num_hi:
                        low, high = int(num_lo), int(num_hi)
                        s = random.randint(low, high)
                        if low != high and same_task:
                            while s == self.mem_output[k]:
                                s = random.randint(low, high)
                        self.mem_output[k] = s
                    elif str_lo and str_hi:
                        low, high = addup(str_lo), addup(str_hi)
                        qw = strup(random.randint(low, high))
                        if str_lo != str_hi and same_task:
                            while qw == self.mem_output[k]:
                                qw = strup(random.randint(low, high))
                        self.mem_output[k] = qw
                    elif choices:
                        choices = list(re.finditer(pattern_sample, choices))
                        if choices:
                            if len(choices) > 1 and same_task:
                                choices = [x for x in choices if x.group('name') != self.mem_output[k]]
                            self.mem_output[k] = random.choices([choice.group('name') for choice in choices],
                                                                weights=[int(choice.group('weight')) if choice.group('weight') else 1 for choice in
                                                                        choices])[0]
                output += f", {name}: {self.mem_output[k]}"
            handle_output(output)

        def rt():
            if self.tree_model.rowCount() == 0:
                return "No tasks found. Add a new task."
            temp = []
            for row in range(self.tree_model.rowCount()):
                item_name = self.tree_model.item(row, 1).text()
                item_weight = int(self.tree_model.item(row, 2).text())
                item_onoff = self.tree_model.item(row, 3).text()
                item_randomizer = self.tree_model.item(row, 4).text()
                if item_onoff == '1' or item_onoff == 'True':
                    temp.append([item_name, item_weight, item_randomizer])
            if not temp:
                return "All tasks are set to OFF"
            temp = random.choices(temp, weights=[int(n[1]) for n in temp])[0]
            del temp[1]  # deletes item_weight
            self.memory = [temp[0]]
            txt_routput.setReadOnly(False)
            txt_routput.setPlainText(temp[1])
            txt_routput.setReadOnly(True)
            self.memory.append(list(re.finditer(patterns[3], temp[1])))  # self.memory[1]: matches, match object
            self.memory.append([m.span() for m in self.memory[1]])  # self.memory[2]: randomizer indices
            self.mem_output = []
            self.mem_index = 0
            self.held = []
            lbl_index.setText(f'{((self.memory[2][0][1] + self.memory[2][0][0]) // 2 - 1) * " "}^')
            rd()

        def complete():
            reg = re.match(pattern_current_task, qle_current_task.text())
            if not reg:
                self.txt_main.append("No task found")
                return
            full_task = reg.group('full_task')
            row_found = find_in_tree_completed(full_task)
            
            if row_found is not None:
                if self.tree_model_completed.item(row_found, 0).text() == self.last_completed_task:
                    if QMessageBox.question(self, 'Confirm', 'Complete the same task again?') != QMessageBox.Yes:
                        return

                completitions = int(self.tree_model_completed.item(row_found, 7).text()) + 1

                conn = sqlite3.connect(completed_db)
                c = conn.cursor()
                c.execute('''
                    UPDATE tasks
                    SET completitions = :completitions
                    WHERE rowid = :rowid
                ''', {
                    'completitions': completitions,
                    'rowid': self.tree_model_completed.item(row_found, 0).data(Qt.ItemDataRole.UserRole)
                })
                conn.commit()
                conn.close()
                
                self.tree_model_completed.item(row_found, 7).setText(str(completitions))
                self.last_completed_task = self.tree_model_completed.item(row_found, 0).text()
            else:
                dialog = QDialog(self)
                dialog.setWindowTitle("Complete menu")
                layout = QVBoxLayout(dialog)

                frame_up = QFrame(dialog)
                frame_down = QFrame(dialog)
                layout.addWidget(frame_up)
                layout.addWidget(frame_down)

                layout_up = QGridLayout(frame_up)
                layout_down = QHBoxLayout(frame_down)

                lbl_keywords = QLabel("Keywords ")
                qle_keywords = QLineEdit()
                qle_keywords.setMaxLength(100)
                layout_up.addWidget(lbl_keywords, 0, 0)
                layout_up.addWidget(qle_keywords, 0, 1)

                lbl_files = QLabel("Store files ")
                bt_files = QPushButton("Upload")
                layout_up.addWidget(lbl_files, 1, 0)
                layout_up.addWidget(bt_files, 1, 1)

                lbl_difficulty = QLabel("Difficulty: 1")
                sld_difficulty = QSlider(Qt.Orientation.Horizontal)
                sld_difficulty.setRange(1, 3)
                sld_difficulty.setPageStep(1)
                sld_difficulty.setTickInterval(1)
                sld_difficulty.setTickPosition(QSlider.TickPosition.TicksBelow)
                sld_difficulty.setMinimumHeight(48)  # easier to touch
                sld_difficulty.valueChanged.connect(
                    lambda value: lbl_difficulty.setText(f"Difficulty: {value}")
                )
                layout_up.addWidget(lbl_difficulty, 2, 0)
                layout_up.addWidget(sld_difficulty, 2, 1)

                bt_cancel = QPushButton("Cancel")
                bt_ok = QPushButton("OK")
                layout_down.addWidget(bt_cancel)
                layout_down.addWidget(bt_ok)

                fnames = []

                def store_files():

                    def files_selected(selected):
                        nonlocal fnames

                        if selected is None:
                            return

                        fnames = selected if isinstance(selected, list) else [selected]

                        bt_files.setText(
                            "Files selected" if len(fnames) > 1
                            else "File selected"
                        )

                    open_files(self, files_selected)

                bt_files.clicked.connect(store_files)
                bt_cancel.clicked.connect(dialog.reject)
                bt_ok.clicked.connect(dialog.accept)

                dialog.adjustSize()

                if dialog.exec() == QDialog.DialogCode.Rejected:
                    return

                name = reg.group('name')
                task_stripped = reg.group('task')
                if task_stripped is None:
                    task_stripped = ""
                conn = sqlite3.connect(completed_db)
                c = conn.cursor()
                datetime_obj = datetime.now()
                c.execute('''INSERT INTO tasks (name, task, keywords, folder_url,
                   datetime, difficulty, completitions) VALUES (
                                                        :name,
                                                        :task,
                                                        :keywords,
                                                        :folder_url,
                                                        :datetime,
                                                        :difficulty,
                                                        :completitions
                                                    )
                        ''', {
                            'name': name,
                            'task': task_stripped,
                            'keywords': qle_keywords.text(),
                            'folder_url': None,
                            'datetime': datetime_obj.isoformat(),
                            'difficulty': sld_difficulty.value(),
                            'completitions': 1
                })

                rowid = c.lastrowid
                folder_url = notes_url / f'{rowid}'  # .../Notes/1
                delete_folder(folder_url)

                c.execute('''
                    UPDATE tasks
                    SET folder_url = :folder_url
                    WHERE rowid = :rowid
                ''', {
                    'folder_url': str(folder_url),
                    'rowid': rowid
                })

                if fnames:
                    folder_url.mkdir(exist_ok=True)
                    for fname in fnames:
                        copy_file(fname, folder_url)

                row_items = [
                    QStandardItem(str(self.tree_model_completed.rowCount() + 1)),
                    QStandardItem(name),
                    QStandardItem(task_stripped),
                    QStandardItem(qle_keywords.text()),
                    QStandardItem(''),
                    QStandardItem(datetime_obj.strftime("%Y-%m-%d")),
                    QStandardItem(str(sld_difficulty.value())),
                    QStandardItem('1')
                ]
                row_items[0].setData(rowid, Qt.ItemDataRole.UserRole)
                row_items[0].setData(self.tree_model_completed.rowCount() + 1, Qt.ItemDataRole.UserRole + 1)
                row_items[2].setData(full_task, Qt.ItemDataRole.UserRole)
                if fnames:
                    row_items[4].setIcon(folder_icon())
                row_items[4].setData(folder_url, Qt.ItemDataRole.UserRole)
                row_items[5].setData(datetime_obj, Qt.ItemDataRole.UserRole)
                row_items[6].setTextAlignment(Qt.AlignCenter)
                row_items[7].setTextAlignment(Qt.AlignCenter)
                conn.commit()
                conn.close()
                self.tree_model_completed.appendRow(row_items)
                self.last_completed_task = row_items[0].text()

            self.add_today_completion()
            self.total_score += 1
            self.lbl_score_all.setText(f'Completed: {self.total_score}')
            self.txt_main.append('Completed')

        def move(n):
            if not self.memory:
                return
            if (n == - 1 and self.mem_index == 0) or (n == 1 and self.mem_index == len(self.memory[2]) - 1):
                return
            else:
                self.mem_index += n
            lbl_index.setText(f'{((self.memory[2][self.mem_index][1] + self.memory[2][self.mem_index][0]) // 2 - 1) * " "}^')

        def hold():
            if not self.memory:
                return
            if self.mem_index in self.held:
                txt_routput_cursor.setPosition(self.memory[2][self.mem_index][0])
                txt_routput_cursor.setPosition(self.memory[2][self.mem_index][1], QTextCursor.MoveMode.KeepAnchor)
                txt_routput_cursor.mergeCharFormat(default_fmt)
                self.held.remove(self.mem_index)
            else:
                txt_routput_cursor.setPosition(self.memory[2][self.mem_index][0])
                txt_routput_cursor.setPosition(self.memory[2][self.mem_index][1], QTextCursor.MoveMode.KeepAnchor)
                txt_routput_cursor.mergeCharFormat(fmt)
                self.held.append(self.mem_index)
        
        def find_in_tree_completed(task):
            for row in range(self.tree_model_completed.rowCount()):
                if self.tree_model_completed.item(row, 2).data(Qt.ItemDataRole.UserRole) == task:
                    return row
            return None


        # Editor frames for add/edit
        edit_frame_1 = QFrame()
        edit_frame_1.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Maximum
        )
        main_layout.addWidget(edit_frame_1)
        edit_layout_1 = QGridLayout(edit_frame_1)

        lbl_name = ClickableLabel('Name:')
        self.qle_name = QLineEdit()
        self.qle_name.setStyleSheet("color: white;")
        lbl_wgt = ClickableLabel('Weight:')
        self.qle_wgt = QLineEdit()
        self.qle_wgt.setStyleSheet("color: white;")
        lbl_onoff = ClickableLabel('On/Off:')
        self.qle_onoff = QLineEdit()
        self.qle_onoff.setStyleSheet("color: white;")
        lbld_routput = ClickableLabel('Randomizer:')
        self.qle_routput = QLineEdit()
        self.qle_routput.setStyleSheet("color: white;")

        lbl_name.setStyleSheet("background-color: #D3D3D3;")
        lbl_wgt.setStyleSheet("background-color: #D3D3D3;")
        lbl_onoff.setStyleSheet("background-color: #D3D3D3;")
        lbld_routput.setStyleSheet("background-color: #D3D3D3;")

        edit_layout_1.addWidget(lbl_name, 0, 0)
        edit_layout_1.addWidget(self.qle_name, 0, 1)
        edit_layout_1.addWidget(lbl_wgt, 0, 2)
        edit_layout_1.addWidget(self.qle_wgt, 0, 3)
        edit_layout_1.addWidget(lbl_onoff, 0, 4)
        edit_layout_1.addWidget(self.qle_onoff, 0, 5)
        edit_layout_1.addWidget(lbld_routput, 1, 0)
        edit_layout_1.addWidget(self.qle_routput, 1, 1, 1, 5)

        # Bottom action buttons
        edit_frame_2 = QFrame()
        edit_frame_2.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Maximum
        )
        main_layout.addWidget(edit_frame_2)
        edit_layout_2 = QGridLayout(edit_frame_2)
        edit_layout_2.setSpacing(0)
        edit_layout_2.setContentsMargins(0, 0, 0, 0)
        bt_update = QPushButton('Update selected')
        bt_add = QPushButton('Add task')
        bt_remove = QPushButton('Remove selected')
        bt_up = QPushButton('Move up')
        bt_down = QPushButton('Move down')
        bt_clear = QPushButton('Clear entries')
        bt_selectall = QPushButton('Select all')

        edit_layout_2.addWidget(bt_update, 0, 0)
        edit_layout_2.addWidget(bt_add, 0, 1)
        edit_layout_2.addWidget(bt_remove, 0, 2)
        edit_layout_2.addWidget(bt_up, 0, 3)
        edit_layout_2.addWidget(bt_down, 0, 4)
        edit_layout_2.addWidget(bt_clear, 0, 5)
        edit_layout_2.addWidget(bt_selectall, 1, 0, 1, 6)

        edit_frame_1.setVisible(False)
        edit_frame_2.setVisible(False)


        def update_task():
            update_row_pos()
            proxy_indexes = self.tree.selectionModel().selectedRows()
            source_indexes = [self.proxy.mapToSource(pindex) for pindex in proxy_indexes]
            selection_rowids = [self.tree_model.itemFromIndex(sindex).data(Qt.ItemDataRole.UserRole) for sindex in source_indexes]
            if not selection_rowids:
                self.txt_main.append('There is no task selected. Select a task in the task table.')
                return
            if len(selection_rowids) > 1 and (not self.focused or self.qle_name in self.focused):
                if QMessageBox.warning(self, 'Warning', 'Do you really want to give multiple tasks the same name?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.Yes:
                    return
            columns = ["name",
                       "weight",
                       "onoff",
                       "randomizer"]
            changes = []
            for n, entry in enumerate([self.qle_name, self.qle_wgt, self.qle_onoff]):
                if not self.focused or entry in self.focused:
                    reg = re.match(patterns[n], entry.text())
                    if not reg:
                        QMessageBox.warning(self, 'Warning', 'Unable to read input. At:\n' + expl[n])
                        entry.setFocus()
                        return
                    changes.append(columns[n])
            if not self.focused or self.qle_routput in self.focused:
                if not self.randomizer_check(self.qle_routput.text(), 2):
                    return
                changes.append("randomizer")
            conn = sqlite3.connect(tasks_db)
            c = conn.cursor()
            command = f"UPDATE tasks SET {','.join([f'{change} = :{change}' for change in changes])} WHERE rowid = :rowid"
            for rowid in selection_rowids:
                c.execute(command, 
                          {
                              'name': self.qle_name.text(),
                              'weight': self.qle_wgt.text(),
                              'onoff': self.qle_onoff.text(),
                              'randomizer': self.qle_routput.text(),
                              'rowid': rowid
                          })
            command = f"SELECT * FROM tasks WHERE rowid in ({', '.join('?' for _ in selection_rowids)})"
            c.execute(command, selection_rowids)
            for task in c.fetchall():
                for column, value in enumerate(task[1:]):  # task[0] is row_pos
                    if columns[column] in changes:
                        if column == 0 and self.memory[0] == self.tree_model.item(task[0] - 1, 1).text():
                            self.memory[0] = self.qle_name.text()
                        self.tree_model.item(task[0] - 1, column + 1).setText(str(value))
            conn.commit()
            conn.close()

            if self.memory:
                if "randomizer" in changes and self.memory[0] == self.qle_name.text():
                    self.memory[1] = list(re.finditer(patterns[3], self.qle_routput.text()))
                    self.memory[2] = [m.span() for m in self.memory[1]]


        def add_task():
            for n, entry in enumerate([self.qle_name, self.qle_wgt, self.qle_onoff]):
                if entry in (self.qle_wgt, self.qle_onoff) and not entry.text():
                    entry.setText('1')
                reg = re.match(patterns[n], entry.text())
                if not reg:
                    QMessageBox.warning(self, 'Error', 'Unable to read input.\n' + expl[n])
                    entry.setFocus()
                    return
                entry.setText(reg.group("target"))
                if n == 0:
                    name = entry.text()
                    names = [self.tree_model.item(row, 1).text() for row in range(self.tree_model.rowCount())]
                    if name in names:
                        m = 0
                        reg2 = re.match(pattern_duplic_name, name)
                        if reg2:
                            while name in names:
                                m += 1
                                name = str(int(reg2.group("num_dupe")) + m).join(name.rsplit(str(int(reg2.group("num_dupe")) + m - 1), 1))
                            continue
                        name += ' (1)'
                        while name in names:
                            m += 1
                            name = str(1 + m).join(name.rsplit(str(m), 1))
                        continue

            self.qle_routput.setText(self.randomizer_check(self.qle_routput.text(), 1))
            conn = sqlite3.connect(tasks_db)
            c = conn.cursor()
            c.execute('''INSERT INTO tasks VALUES
                    (
                    :row_pos,
                    :name,
                    :weight,
                    :onoff,
                    :randomizer
                    )
                ''', {
                        'row_pos': str(self.tree_model.rowCount() + 1),
                        'name': name,
                        'weight': self.qle_wgt.text(),
                        'onoff': self.qle_onoff.text(),
                        'randomizer': self.qle_routput.text(),
                    }
            )
            row_items = [
                QStandardItem(str(self.tree_model.rowCount() + 1)),
                QStandardItem(name),
                QStandardItem(self.qle_wgt.text()),
                QStandardItem(self.qle_onoff.text()),
                QStandardItem(self.qle_routput.text()),
            ]
            row_items[0].setData(c.lastrowid, Qt.ItemDataRole.UserRole)
            row_items[0].setData(self.tree_model.rowCount() + 1, Qt.ItemDataRole.UserRole + 1)
            row_items[2].setTextAlignment(Qt.AlignCenter)
            row_items[3].setTextAlignment(Qt.AlignCenter)
            self.tree_model.appendRow(row_items)
            conn.commit()
            conn.close()

        def remove_selected():
            if self.tree.isVisible():
                db = tasks_db
                model = self.tree_model
                selection_model = self.tree.selectionModel()
                selection = [self.proxy.mapToSource(pindex) for pindex in selection_model.selectedRows()]
            elif self.tree_completed.isVisible():
                db = completed_db
                model = self.tree_model_completed
                selection_model = self.tree_completed.selectionModel()
                selection = [self.proxy_completed.mapToSource(pindex) for pindex in selection_model.selectedRows()]
            else:
                return
        
            if not selection:
                return
            if QMessageBox.question(self, 'Warning!', 'Delete the selected tasks and any stored files?') != QMessageBox.Yes:
                return
            conn = sqlite3.connect(db)
            c = conn.cursor()
            rows = sorted({index.row() for index in selection}, reverse=True)
            for row in rows:
                row_item = model.item(row, 0)
                rowid = int(row_item.data(Qt.ItemDataRole.UserRole))
                if db == completed_db:
                    try:
                        delete_folder(model.item(row, 4).data(Qt.ItemDataRole.UserRole))
                    except OSError as e:
                        self.txt_main.append(f"Task not removed, cannot delete its files: {e}")
                        continue
                c.execute('DELETE from tasks WHERE rowid=?', (rowid,))
                model.removeRow(row)
            conn.commit()
            conn.close()
            numerate(model)

        def up():
            selection_model = self.tree.selectionModel()
            selection = selection_model.selectedRows()

            if selection:
                header = self.tree.header()

                if header.isSortIndicatorShown():
                    sort_column = header.sortIndicatorSection()
                    sort_order = header.sortIndicatorOrder()
                    if sort_order == Qt.SortOrder.DescendingOrder:
                        selection = [self.proxy.mapToSource(pindex) for pindex in selection]
                else:
                    return

                if sort_column != 0:
                    self.txt_main.append("Moving rows only works when 'No.' column is sorted.")
                    return
                
                for index in selection:
                    row = index.row()

                    if sort_order == Qt.SortOrder.AscendingOrder:
                        if row == 0:
                            continue
                        items = self.tree_model.takeRow(row)
                        items[0].setText(str(row))
                        items[0].setData(row, Qt.ItemDataRole.UserRole + 1)
                        self.tree_model.insertRow(row - 1, items)
                    else:
                        if row == self.tree_model.rowCount() - 1:
                            continue
                        items = self.tree_model.takeRow(row)
                        items[0].setText(str(row + 2))
                        items[0].setData(row + 2, Qt.ItemDataRole.UserRole + 1)
                        self.tree_model.insertRow(row + 1, items)
                        index = self.proxy.mapFromSource(self.tree_model.index(row + 1, index.column(), index.parent()))
                    selection_model.select(
                        index,
                        QItemSelectionModel.SelectionFlag.Select
                        | QItemSelectionModel.SelectionFlag.Rows
                    )
                numerate(self.tree_model)

        def down():
            selection_model = self.tree.selectionModel()
            selection = selection_model.selectedRows()

            if selection:
                header = self.tree.header()

                if header.isSortIndicatorShown():
                    sort_column = header.sortIndicatorSection()
                    sort_order = header.sortIndicatorOrder()
                    if sort_order == Qt.SortOrder.DescendingOrder:
                        selection = [self.proxy.mapToSource(pindex) for pindex in selection]
                else:
                    return

                if sort_column != 0:
                    self.txt_main.append("Moving rows only works when 'No.' column is sorted.")
                    return

                for index in reversed(selection):
                    row = index.row()

                    if sort_order == Qt.SortOrder.AscendingOrder:
                        if row == self.tree_model.rowCount() - 1:
                            continue
                        items = self.tree_model.takeRow(row)
                        items[0].setText(str(row + 2))
                        items[0].setData(row + 2, Qt.ItemDataRole.UserRole + 1)
                        self.tree_model.insertRow(row + 1, items)
                    else:
                        if row == 0:
                            continue
                        items = self.tree_model.takeRow(row)
                        items[0].setText(str(row))
                        items[0].setData(row, Qt.ItemDataRole.UserRole + 1)
                        self.tree_model.insertRow(row - 1, items)

                if sort_order == Qt.SortOrder.AscendingOrder:
                    selection = [self.proxy.mapFromSource(self.tree_model.index(index.row() + 1, index.column(), index.parent())) for index in selection]
                else:
                    selection = [self.proxy.mapFromSource(self.tree_model.index(index.row() - 1, index.column(), index.parent())) for index in selection]
                
                for index in selection:
                    selection_model.select(
                        index,
                        QItemSelectionModel.SelectionFlag.Select
                        | QItemSelectionModel.SelectionFlag.Rows
                    )
                numerate(self.tree_model)

        def double_click(index):  # focuses the entry when clicking a value in the treeview
            if not index.isValid():
                return

            self.doubleClicked = True
            entries = edit_frame_1.findChildren(QLineEdit)
            column = index.column()
            if column == 0:
                entry = entries[0]
            else:
                entry = entries[column - 1]
            entry.setFocus()
            entry.selectAll()

        def open_notes(index):
            row = self.proxy_completed.mapToSource(index).row()
            folder = Path(self.tree_model_completed.item(row, 4).data(Qt.ItemDataRole.UserRole))

            dialog = QDialog(self)
            dialog.setWindowTitle("Files")
            dialog.setMinimumSize(320, 400)
            layout = QVBoxLayout(dialog)
            file_list = QListWidget()
            bt_add_files = QPushButton("Add files")
            bt_close = QPushButton("Close")
            layout.addWidget(file_list)
            layout.addWidget(bt_add_files)
            layout.addWidget(bt_close)

            def refresh():
                file_list.clear()
                if not folder.is_dir():
                    return
                for path in sorted(folder.rglob("*")):
                    if path.is_file():
                        item = QListWidgetItem(str(path.relative_to(folder)))
                        item.setData(Qt.ItemDataRole.UserRole, str(path))
                        file_list.addItem(item)

            def view_file(item):
                try:
                    _picker_activity.openFile(item.data(Qt.ItemDataRole.UserRole))
                except Exception as e:
                    QMessageBox.warning(dialog, "Cannot open file", str(e))

            def files_selected(selected):
                if selected is None:
                    return
                folder.mkdir(exist_ok=True)
                for fname in selected if isinstance(selected, list) else [selected]:
                    copy_file(fname, folder)
                self.tree_model_completed.item(row, 4).setIcon(folder_icon())
                refresh()

            file_list.itemClicked.connect(view_file)
            bt_add_files.clicked.connect(lambda: open_files(self, files_selected))
            bt_close.clicked.connect(dialog.accept)

            refresh()
            dialog.exec()


        def edit_completed(rows, column):
            """Set Keywords (3) or Difficulty (6) for rows of the completed model."""
            model = self.tree_model_completed
            current = model.item(rows[0], column).text()
            if column == 3:
                value, ok = QInputDialog.getText(
                    self, "Edit keywords", f"Keywords ({len(rows)} selected)",
                    QLineEdit.EchoMode.Normal, current)
                value = value.strip()[:100]
                field = "keywords"
            else:
                value, ok = QInputDialog.getInt(
                    self, "Edit difficulty", f"Difficulty 1-3 ({len(rows)} selected)",
                    int(current or 1), 1, 3)
                field = "difficulty"
            if not ok:
                return

            conn = sqlite3.connect(completed_db)
            conn.executemany(
                f"UPDATE tasks SET {field} = ? WHERE rowid = ?",
                [(value, model.item(row, 0).data(Qt.ItemDataRole.UserRole))
                 for row in rows])
            conn.commit()
            conn.close()

            for row in rows:
                model.item(row, column).setText(str(value))

        def completed_double_click(index):
            if not index.isValid():
                return
            if index.column() in (3, 6):
                row = self.proxy_completed.mapToSource(index).row()
                edit_completed([row], index.column())
            elif index.column() == 4:
                open_notes(index)

        # Connections
        bt_ewm_clear.clicked.connect(self.ewm_clear)
        bt_ewm_add.clicked.connect(self.ewm_add_another)
        bt_ewm_calculate.clicked.connect(self.ewm_find_weights)
        bt_ewm_close.clicked.connect(self.show_hide_ewm)
        bt_rl.clicked.connect(rl)
        bt_rd.clicked.connect(rd)
        bt_rt.clicked.connect(rt)
        bt_clear.clicked.connect(lambda: self.txt_main.clear())
        bt_complete.clicked.connect(complete)
        bt_edit.clicked.connect(toggle_edit_frames)
        bt_update.clicked.connect(update_task)
        bt_add.clicked.connect(add_task)
        bt_remove.clicked.connect(remove_selected)
        bt_up.clicked.connect(up)
        bt_down.clicked.connect(down)
        bt_clear.clicked.connect(self.clear_entries)
        bt_selectall.clicked.connect(self.select_all)
        bt_left.clicked.connect(lambda: move(-1))
        bt_right.clicked.connect(lambda: move(1))
        bt_hold.clicked.connect(hold)
        bt_tasks.clicked.connect(bt_call1)
        bt_completed_tasks.clicked.connect(bt_call2)
        self.qle_name.returnPressed.connect(update_task)
        self.qle_wgt.returnPressed.connect(update_task)
        self.qle_onoff.returnPressed.connect(update_task)
        self.qle_routput.returnPressed.connect(update_task)
        self.tree.doubleClicked.connect(double_click)
        self.tree_completed.doubleClicked.connect(completed_double_click)
        qle_current_task.textChanged.connect(lambda text: settings.setValue("NextTask", text))


        def create_databases():
            conn = sqlite3.connect(tasks_db)
            c = conn.cursor()
            c.execute('''CREATE TABLE if not exists tasks (
                    row_pos integer,
                    name text,
                    weight integer,
                    onoff integer,
                    randomizer text)
                    ''')
            conn.commit()
            conn.close()
            conn = sqlite3.connect(completed_db)
            c = conn.cursor()
            c.execute('''CREATE TABLE if not exists tasks (
                    name text,
                    task text,
                    keywords text,
                    folder_url text,
                    datetime text,
                    difficulty integer,
                    completitions integer)
                    ''')
            # upgrade databases created before the difficulty column
            columns = [info[1] for info in c.execute('PRAGMA table_info(tasks)')]
            if 'difficulty' not in columns:
                c.execute('ALTER TABLE tasks ADD COLUMN difficulty integer')
            conn.commit()
            conn.close()

        def query_database():
            conn = sqlite3.connect(tasks_db)
            c = conn.cursor()
            c.execute('SELECT rowid, * FROM tasks') # rowid is first so it is task[0]
            tasks = c.fetchall()
            conn.close()
            tasks.sort(key=lambda task: int(task[1]))
            for task in tasks:
                row_items = [
                    QStandardItem(str(task[1])),
                    QStandardItem(task[2]),
                    QStandardItem(str(task[3])),
                    QStandardItem(str(task[4])),
                    QStandardItem(task[5] if task[5] else default_rizer),
                ]
                row_items[0].setData(task[0], Qt.ItemDataRole.UserRole)
                row_items[0].setData(task[1], Qt.ItemDataRole.UserRole + 1)
                row_items[2].setTextAlignment(Qt.AlignCenter)
                row_items[3].setTextAlignment(Qt.AlignCenter)
                self.tree_model.appendRow(row_items)

            conn = sqlite3.connect(completed_db)
            c = conn.cursor()
            c.execute('''SELECT rowid, name, task, keywords, folder_url,
                            datetime, difficulty, completitions
                        FROM tasks''')
            ctasks = c.fetchall()
            conn.close()
            for n, ctask in enumerate(ctasks):
                if ctask[5]:
                    datetime_obj = datetime.fromisoformat(ctask[5])
                    datetime_strf = datetime_obj.strftime("%Y-%m-%d")
                else:
                    datetime_obj = None
                    datetime_strf = None
                if ctask[6]:
                    difficulty = ctask[6]
                else:
                    difficulty = 1
                if ctask[7]:
                    completitions = ctask[7]
                else:
                    completitions = 1
                self.total_score += completitions
                row_items = [
                    QStandardItem(str(n + 1)),
                    QStandardItem(ctask[1]),
                    QStandardItem(ctask[2]),
                    QStandardItem(ctask[3]),
                    QStandardItem(''),
                    QStandardItem(datetime_strf),
                    QStandardItem(str(difficulty)),
                    QStandardItem(str(completitions)),
                ]
                row_items[0].setData(ctask[0], Qt.ItemDataRole.UserRole)
                row_items[0].setData(n + 1, Qt.ItemDataRole.UserRole + 1)
                row_items[2].setData(f"{ctask[1]}, {ctask[2]}", Qt.ItemDataRole.UserRole)
                if Path(ctask[4]).is_dir():
                    row_items[4].setIcon(folder_icon())
                row_items[4].setData(ctask[4], Qt.ItemDataRole.UserRole)
                row_items[5].setData(datetime_obj, Qt.ItemDataRole.UserRole)
                row_items[6].setTextAlignment(Qt.AlignCenter)
                row_items[7].setTextAlignment(Qt.AlignCenter)
                self.tree_model_completed.appendRow(row_items)

        create_databases()
        query_database()

        self.lbl_score_all.setText(f'Completed: {self.total_score}')
        qle_current_task.setText(settings.value("NextTask", ""))


    def today_count(self):
        if settings.value("today/date", "") != date.today().isoformat():
            return 0
        return int(settings.value("today/count", 0))

    def update_today_label(self):
        self.lbl_score.setText(f"Completed today: {self.today_count()}")

    def add_today_completion(self):
        count = self.today_count() + 1
        settings.setValue("today/date", date.today().isoformat())
        settings.setValue("today/count", count)
        self.update_today_label()

    def show_hide_ewm(self):
        if self.txt_main.isVisible():
            self.txt_main.hide()
            self.frame_ewm.show()
            self.qle_selection.setText(", ".join([str(self.proxy.mapToSource(pindex).row() + 1) for pindex in self.tree.selectionModel().selectedRows()]))
        else:
            self.frame_ewm.hide()
            self.txt_main.show()
            self.ewm_clear()

    def ewm_clear(self):
        for column in range(self.tree_model.columnCount()):
            for row in self.ewm_all_rows:
                self.tree_model.item(row, column).setBackground(QBrush())
        self.ewm_rows.clear()
        self.ewm_chances.clear()
        self.ewm_all_rows.clear()
        self.txt_ewm.clear()

    def ewm_calc(self, sum_chance):
        results = []
        if sum_chance == 1:
            fracs = []
            for i in range(len(self.ewm_rows)):
                n = len(self.ewm_rows[i])
                chance = self.ewm_chances[i]
                fracs.append(Fraction(str(chance)) / n)  # convert fraction to have integer numerators, useful for lowest common multiplier
            results = [x * lcm(*[frac.denominator for frac in fracs]) for x in fracs]
        else:
            for i in range(len(self.ewm_rows)):
                chance = self.ewm_chances[i]
                n = len(self.ewm_rows[i])
                rw = 0
                for row in range(self.tree_model.rowCount()):
                    if row not in self.ewm_all_rows and self.tree_model.item(row, 3).text() == '1':
                        rw += int(self.tree_model.item(row, 2).text())

                results.append(rw/n*chance/(1-sum_chance))

        self.txt_ewm.clear()
        for i in range(len(self.ewm_rows)):
            self.txt_ewm.append(f"Selection {i + 1}")
            self.txt_ewm.append(f"Rows: {[row + 1 for row in self.ewm_rows[i]]}")
            self.txt_ewm.append(f"Chance: {self.ewm_chances[i]*100}%")
            self.txt_ewm.append(f"Weights for selection {i + 1}: {results[i]:.2f}")

        for column in range(self.tree_model.columnCount()):
            for row in self.ewm_rows[-1]:
                self.tree_model.item(row, column).setBackground(QColor("#444444"))

        return results

    def ewm_add_another(self):
        for qle in (self.qle_selection, self.qle_chance):
            if not qle.text():
                qle.setFocus()
                QMessageBox.critical(self, 'Error', 'Empty entry')
                return

        try:
            selection = [int(row.strip()) - 1 for row in self.qle_selection.text().split(',')]
        except ValueError:
            QMessageBox.critical(self, 'Error', f'Selection entry must have only comma separated numbers')
            return

        for row in selection:
            if row in self.ewm_all_rows:
                self.qle_selection.setFocus()
                QMessageBox.critical(self, 'Error', f'Row No. {row + 1} is already selected')
                return
            if self.tree_model.item(row, 3).text() == '0':
                QMessageBox.critical(self, 'Error', f'Row No. {row + 1} is not enabled. You should change "On/Off" to 1 first')
                return

        try:
            chance = float(self.qle_chance.text())
        except ValueError:
            QMessageBox.critical(self, 'Error', f'Chance entry must be a number')
            return

        if not (0 < chance < 1):
            QMessageBox.critical(self, 'Error', f'Chance must be between 0 and 1')
            return
        
        self.ewm_chances.append(chance)
        sum_chance = sum(self.ewm_chances)

        if sum_chance > 1:
            QMessageBox.critical(self, 'Error', f'Sum of all chances must not be over 1')
            del self.ewm_chances[-1]
            return

        self.ewm_all_rows.extend(selection)
        self.ewm_rows.append(selection)
        self.qle_selection.setText('')
        self.qle_chance.setText('')

        self.ewm_calc(sum_chance)

    def ewm_find_weights(self):
        if not self.ewm_all_rows:
            for qle in (self.qle_selection, self.qle_chance):
                if not qle.text():
                    qle.setFocus()
                    QMessageBox.critical(self, 'Error', 'Empty entry')
                    return

        if self.qle_selection.text() and self.qle_chance.text():
            try:
                selection = [int(row.strip()) - 1 for row in self.qle_selection.text().split(',')]
            except ValueError:
                QMessageBox.critical(self, 'Error', f'Selection entry must have only comma separated numbers')
                return

            try:
                chance = float(self.qle_chance.text())
            except ValueError:
                QMessageBox.critical(self, 'Error', f'Chance entry must be a number')
                return

            if not (0 < chance < 1):
                QMessageBox.critical(self, 'Error', f'Chance must be between 0 and 1')
                return

            self.ewm_chances.append(chance)
            self.ewm_all_rows.extend(selection)
            self.ewm_rows.append(selection)

        sum_chance = sum(self.ewm_chances)

        if sum_chance > 1:
            QMessageBox.critical(self, 'Error', f'Sum of all chances must not be over 1')
            del self.ewm_chances[-1]
            return

        results = self.ewm_calc(sum_chance)

        if QMessageBox.question(self, 'Apply', 'Apply the weights?') != QMessageBox.Yes:
            return

        update_row_pos()
        conn = sqlite3.connect(tasks_db)
        c = conn.cursor()
        for i in range(len(self.ewm_rows)):
            selection_rowids = [self.tree_model.item(row, 0).data(Qt.ItemDataRole.UserRole) for row in self.ewm_rows[i]]
            command = "UPDATE tasks SET weight = :weight WHERE rowid = :rowid"
            for rowid in selection_rowids:
                c.execute(command, 
                            {
                                'weight': max(round(results[i]), 1),
                                'rowid': rowid
                            })
            command = f"SELECT * FROM tasks WHERE rowid in ({', '.join('?' for _ in selection_rowids)})"
            c.execute(command, selection_rowids)
            for task in c.fetchall():
                self.tree_model.item(task[0] - 1, 2).setText(str(task[2]))
        conn.commit()
        conn.close()

        self.show_hide_ewm()

    def select_all(self):
        if self.tree.isVisible():
            tree = self.tree
        elif self.tree_completed.isVisible():
            tree = self.tree_completed
        else:
            return

        selection_model = tree.selectionModel()

        for row in range(tree.model().rowCount()):
            index = tree.model().index(row, 0)

            if not selection_model.isSelected(index):
                selection_model.select(
                    index,
                    QItemSelectionModel.SelectionFlag.Select |
                    QItemSelectionModel.SelectionFlag.Rows
                )

    def clear_entries(self):
        self.qle_name.setText('')
        self.qle_wgt.setText('')
        self.qle_onoff.setText('')
        self.qle_routput.setText('')

    def select_task(self):
        values = [
            self.tree_model.item(
                self.active_task,
                column
            ).text()
            for column in range(self.tree_model.columnCount())
        ]

        qles = [self.qle_name, self.qle_wgt, self.qle_onoff, self.qle_routput]
        for n, entry in enumerate(qles):
            if self.focused and entry in self.focused and qles[n].text() != self.tree_model.item(self.active_task, n + 1).text():
                continue
            else:
                qles[n].setText(values[n + 1])
                if n in (0, 3):
                    qles[n].setCursorPosition(0)

    def escape(self):
        if self.tree.isVisible():
            tree = self.tree
            proxy = self.proxy
        elif self.tree_completed.isVisible():
            tree = self.tree_completed
            proxy = self.proxy_completed
        else:
            return

        proxy_indexes = tree.selectionModel().selectedRows()
        selection = [proxy.mapToSource(pindex) for pindex in proxy_indexes]
        for index in selection:
            tree.selectionModel().select(
                index,
                QItemSelectionModel.SelectionFlag.Deselect |
                QItemSelectionModel.SelectionFlag.Rows
            )

    def click_press(self, pindex):
        index = self.proxy.mapToSource(pindex)
        if index.row() != -1:
            self.active_task = index.row()

    def click_release(self):
        if self.doubleClicked:
            self.doubleClicked = False
            return
        if self.active_task is not None:
            self.select_task()
            if self.frame_ewm.isVisible():
                self.qle_selection.setText(", ".join([str(self.proxy.mapToSource(pindex).row() + 1) for pindex in self.tree.selectionModel().selectedRows()]))
        else:
            self.escape()

    def randomizer_check(self, target, mode):
        if not target:
            return default_rizer
        
        reg = list(re.finditer(patterns[3], target))
        if not reg:
            if mode in (1, 2):
                self.qle_routput.setFocus()
                QMessageBox.warning(self, 'Error', f"Unable to read randomizer input.\n{expl[3]}"
                    + ("\nUsing default instead" if mode == 1 else "")
                )
            return default_rizer if mode in (1, 3) else None

        rizer = []
        for repet in reg:
            if repet.group("num_lo"):
                if int(repet.group("num_lo")) > int(repet.group("num_hi")):
                    self.txt_main.append(f"Skipped: {repet.group('match')}. Try: {repet.group('name')} ([{repet.group('num_hi')}-{repet.group('num_lo')}])")
                    continue
                rizer.append(f'{repet.group("name")} [{repet.group("num_lo")}-{repet.group("num_hi")}]')
            elif repet.group("str_lo"):
                if addup(repet.group("str_lo")) > addup(repet.group("str_hi")):
                    self.txt_main.append(f"Skipped: {repet.group('match')}. Try: {repet.group('name')} ([{repet.group('str_hi')}-{repet.group('str_lo')}])")
                    continue
                rizer.append(f'{repet.group("name")} [{repet.group("str_lo")}-{repet.group("str_hi")}]')
            else:
                reg2 = list(re.finditer(pattern_sample, repet.group("choices")))
                items = [f"{r.group('name')}/{r.group('weight')}" if r.group("weight") else r.group("name") for r in reg2]
                rizer.append(f'{repet.group("name")} [{", ".join(items)}]')
        rizer = ', '.join(rizer)
        if mode == (1,) or mode == (2,):
            self.qle_routput.setText(rizer)
        return rizer

    def export_tasks(self, tree):
        model = tree.model().sourceModel()

        row_items_list = [
            [model.item(row, column) for column in range(model.columnCount())]
            for row in range(model.rowCount())
        ]
        row_items_list.sort(key=lambda row_items: int(row_items[0].text()))

        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)

        if tree == self.tree:
            for row_items in row_items_list:
                writer.writerow([item.text() for item in row_items])

        elif tree == self.tree_completed:
            for row_items in row_items_list:
                date = row_items[5].data(Qt.ItemDataRole.UserRole)
                writer.writerow([
                    row_items[0].data(Qt.ItemDataRole.UserRole),
                    *[item.text() for item in row_items[1:3]],
                    f"[{row_items[3].text()}]",
                    date.isoformat() if date else "",
                    row_items[6].text(),   # difficulty
                    row_items[7].text()    # completitions

                ])

        def export_result(result):
            if not result.get("saved"):
                if not result.get("cancelled"):
                    QMessageBox.critical(self, "Export error",
                                         result.get("error", "Unable to save file."))
                return

            self.txt_main.append("Export completed.")

            if (tree == self.tree_completed
                    and notes_url.is_dir() and any(notes_url.iterdir())
                    and QMessageBox.question(
                        self, 'Backup Notes?',
                        'Do you also want to export the Notes folder?') == QMessageBox.Yes):
                export_folder(self, notes_url, notes_result)

        def notes_result(result):
            if result.get("ok"):
                self.txt_main.append("Notes exported.")
            elif not result.get("cancelled"):
                QMessageBox.critical(self, "Export error",
                                     result.get("error", "Unable to export Notes."))

        filename = "tasks.txt" if tree == self.tree else "completed_tasks.txt"
        save_file(self, buffer.getvalue(), export_result,
                  filter="txt", filename=filename)
                    

    def import_tasks(self, db):
        notes_import = None

        if db == completed_db:
            dialog = QDialog(self)
            dialog.setWindowTitle("Import menu")
            layout = QVBoxLayout(dialog)

            frame_up = QFrame(dialog)
            frame_down = QFrame(dialog)
            layout.addWidget(frame_up)
            layout.addWidget(frame_down)

            layout_up = QGridLayout(frame_up)
            layout_down = QHBoxLayout(frame_down)

            lbl_file = QLabel("Select file ")
            bt_file = QPushButton("Select")
            layout_up.addWidget(lbl_file, 0, 0)
            layout_up.addWidget(bt_file, 0, 1)

            lbl_notes = QLabel("Select 'Notes' folder (optional) ")
            bt_notes = QPushButton("Select")
            layout_up.addWidget(lbl_notes, 1, 0)
            layout_up.addWidget(bt_notes, 1, 1)

            bt_cancel = QPushButton("Cancel")
            bt_ok = QPushButton("OK")
            layout_down.addWidget(bt_cancel)
            layout_down.addWidget(bt_ok)

            fname = ""

            def set_busy(busy):
                for button in (bt_ok, bt_file, bt_notes):
                    button.setEnabled(not busy)

            def select_file():

                def file_selected(selected):
                    nonlocal fname

                    if not isValid(dialog):  # closed while picking
                        return
                    set_busy(False)

                    if selected is None:
                        return

                    fname = selected[0] if isinstance(selected, list) else selected
                    bt_file.setText("File selected")

                set_busy(True)
                open_files(self, file_selected, filter="txt")

            def select_notes():

                def notes_selected(folder):
                    nonlocal notes_import

                    if not isValid(dialog):
                        return
                    set_busy(False)

                    if folder is None:
                        bt_notes.setText("Select")
                        notes_import = None
                        return

                    notes_import = Path(folder)
                    bt_notes.setText('Folder selected')

                set_busy(True)
                bt_notes.setText("Copying...")
                open_folder(self, notes_selected)

            bt_file.clicked.connect(select_file)
            bt_notes.clicked.connect(select_notes)

            bt_cancel.clicked.connect(dialog.reject)
            bt_ok.clicked.connect(dialog.accept)

            dialog.adjustSize()

            if dialog.exec() == QDialog.DialogCode.Rejected:
                return
        elif db == tasks_db:
            fname = None
        else:
            raise ValueError(f"Invalid database: {db}")

        def import_selected_file(fname):
            if not fname:
                return
            try:
                with open(fname, 'r', newline="", encoding="utf-8-sig") as f:
                    conn = sqlite3.connect(db)
                    c = conn.cursor()
                    reader = csv.reader(f)

                    if db == tasks_db:
                        row_items_list = []
                        c.execute('SELECT * FROM tasks')
                        tasks = c.fetchall()
                        names = [task[1] for task in tasks]
                        for row in reader:
                            if len(row) < 2:
                                self.txt_main.append(f"Skipped: {row}. Try: [row_pos, name]")
                                continue
                            try:
                                row_pos = int(row[0])
                            except ValueError:
                                self.txt_main.append(f"Invalid row value: {row[0]}, for row: {row}")
                                continue
                            name = row[1]
                            if name in names:
                                continue
                            if row_pos <= self.tree_model.rowCount():
                                row_pos = self.tree_model.rowCount() + 1
                            try:
                                try:
                                    weight = int(row[2])
                                    onoff = int(row[3])
                                except ValueError:
                                    self.txt_main.append(f"Invalid weight or onoff value: {row[2]}, {row[3]}, for row: {row}")
                                    continue
                            except IndexError:
                                weight = 1
                                onoff = 1
                            rizer = self.randomizer_check(row[4], 3)
                            c.execute('INSERT INTO tasks VALUES (:row_pos, :name, :weight, :onoff, :randomizer)',
                                        {
                                            'row_pos': row_pos,
                                            'name': name,
                                            'weight': weight,
                                            'onoff': onoff,
                                            'randomizer': rizer
                                        })
                            row_items = [
                                QStandardItem(str(row_pos)),
                                QStandardItem(name),
                                QStandardItem(str(weight)),
                                QStandardItem(str(onoff)),
                                QStandardItem(rizer),
                            ]
                            row_items[0].setData(c.lastrowid, Qt.ItemDataRole.UserRole)
                            row_items[0].setData(row_pos, Qt.ItemDataRole.UserRole + 1)
                            row_items[2].setTextAlignment(Qt.AlignCenter)
                            row_items[3].setTextAlignment(Qt.AlignCenter)
                            row_items_list.append(row_items)
                            names.append(name)
                        if row_items_list:
                            row_items_list.sort(key=lambda row_items: int(row_items[0].text()))
                            for row_items in row_items_list:
                                self.tree_model.appendRow(row_items)
                    elif db == completed_db:
                        c.execute('SELECT rowid, * FROM tasks')
                        ctasks = c.fetchall()
                        ctask_ids = [ctask[0] for ctask in ctasks]
                        ctask_names = [f"{ctask[1]}, {ctask[2]}" for ctask in ctasks]
                        for row in reader:
                            if len(row) < 2:
                                self.txt_main.append(f"Skipped: {row}. Try: [row_pos, name]")
                                continue
                            try:
                                sql_ID = int(row[0])  # for matching the Notes folder
                            except ValueError:
                                self.txt_main.append(f"Invalid sql_ID: {row[0]}, for row: {row}")
                                continue
                            name = row[1]
                            try:
                                task = row[2]
                            except IndexError:
                                task = ""
                            try:
                                keywords = row[3].replace("[","",1).rsplit(']', 1)[0]
                            except IndexError:
                                keywords = ""
                            try:
                                datetime_iso = row[4]
                                try:
                                    datetime_obj = datetime.fromisoformat(datetime_iso)
                                    datetime_strf = datetime_obj.strftime("%Y-%m-%d")
                                except:
                                    datetime_obj = None
                                    datetime_strf = None
                            except IndexError:
                                datetime_iso = ""
                                datetime_obj = None
                                datetime_strf = None
                            try:
                                difficulty = int(row[5])
                                if difficulty not in (1, 2, 3):
                                    difficulty = 1
                            except (ValueError, IndexError):
                                difficulty = 1
                            try:
                                completitions = int(row[6])
                            except (ValueError, IndexError):
                                completitions = 1
                            key = f"{name}, {task}"
                            if key in ctask_names:
                                original_id = ctask_ids[ctask_names.index(key)]
                                msg = f"'{key}' already completed."

                                if notes_import:
                                    diff = folder_diff(notes_url / str(original_id),
                                                       notes_import / str(sql_ID))
                                    lines = [f"  {label}: {', '.join(names)}"
                                             for label, names in diff.items() if names]
                                    if lines:
                                        msg += (f" Files differ (original ID {original_id}, "
                                                f"imported ID {sql_ID}):\n" + "\n".join(lines))
                                    else:
                                        msg += " No file differences."

                                self.txt_main.append(msg)
                                continue
                            c.execute('''INSERT INTO tasks (name, task, keywords, folder_url,
                                            datetime, difficulty, completitions) VALUES (
                                            :name,
                                            :task,
                                            :keywords,
                                            :folder_url,
                                            :datetime,
                                            :difficulty,
                                            :completitions)
                                        ''',
                                        {
                                            'name': name,
                                            'task': task,
                                            'keywords': keywords,
                                            'folder_url': None,
                                            'datetime': datetime_iso,
                                            'difficulty': difficulty,
                                            'completitions': completitions
                                        })

                            rowid = c.lastrowid
                            folder_url = notes_url / f'{rowid}'
                            delete_folder(folder_url)

                            c.execute('''
                                UPDATE tasks
                                SET folder_url = :folder_url
                                WHERE rowid = :rowid
                            ''', {
                                'folder_url': str(folder_url),
                                'rowid': rowid
                            })

                            if notes_import:
                                source_folder = notes_import / str(sql_ID)

                                if source_folder.exists() and any(source_folder.iterdir()):
                                    folder_url.mkdir(exist_ok=True)

                                    copy_directory(source_folder, folder_url)

                            row_items = [
                                QStandardItem(str(self.tree_model_completed.rowCount() + 1)),
                                QStandardItem(name),
                                QStandardItem(task),
                                QStandardItem(keywords),
                                QStandardItem(''),
                                QStandardItem(datetime_strf),
                                QStandardItem(str(difficulty)),
                                QStandardItem(str(completitions)),
                            ]
                            row_items[0].setData(rowid, Qt.ItemDataRole.UserRole)
                            row_items[0].setData(self.tree_model_completed.rowCount() + 1, Qt.ItemDataRole.UserRole + 1)
                            row_items[2].setData(f"{name}, {task}", Qt.ItemDataRole.UserRole)
                            if folder_url.exists():
                                row_items[4].setIcon(folder_icon())
                            row_items[4].setData(str(folder_url), Qt.ItemDataRole.UserRole)
                            row_items[5].setData(datetime_obj, Qt.ItemDataRole.UserRole)
                            row_items[6].setTextAlignment(Qt.AlignCenter)
                            row_items[7].setTextAlignment(Qt.AlignCenter)
                            self.tree_model_completed.appendRow(row_items)
                            ctask_names.append(f"{name}, {task}")
                            ctask_ids.append(rowid)
                            self.total_score += completitions
                        self.lbl_score_all.setText('Completed: ' + str(self.total_score))
                    conn.commit()
                    conn.close()
            except FileNotFoundError:
                QMessageBox.critical(self, 'Error', f"{fname} file not found")

        if db == tasks_db:
            open_files(self, import_selected_file, filter="txt")
            return

        import_selected_file(fname)

    def network(self):
        if __name__ == '__main__':
            self.close()
            QApplication.quit()
        else:
            self.close()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.aboutToQuit.connect(update_row_pos)
    w = NextTask()
    w.showMaximized()
    sys.exit(app.exec())
