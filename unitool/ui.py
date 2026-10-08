"""Окно приложения. Долгие операции выполняются в рабочем потоке."""

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from unitool.core import parse_numbers, scan, transfer


class Worker(QThread):
    result = Signal(object)
    failed = Signal(str)
    progress = Signal(int, str)

    def __init__(self, action, parent):
        super().__init__(parent)
        self.action = action

    def run(self):
        try:
            self.result.emit(self.action(self.progress.emit))
        except Exception as error:
            self.failed.emit(str(error))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Unitool — перенос по списку")
        self.resize(1000, 760)
        self.matches = []
        self.worker = None
        self.plan = None
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        title = QLabel("Перенос файлов и папок по списку чисел")
        title.setStyleSheet("font-size: 20px; font-weight: bold; margin: 8px 0;")
        layout.addWidget(title)
        hint = QLabel(
            "Вставьте числа, столбец из Excel или Markdown-таблицу. "
            "Ищем в именах на первом уровне; папки копируем целиком."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.inputs = QWidget()
        form = QVBoxLayout(self.inputs)
        form.setContentsMargins(0, 0, 0, 0)
        self.numbers = QPlainTextEdit()
        self.numbers.setPlaceholderText("12345678\n22334455\n00112233")
        self.numbers.setMaximumHeight(140)
        form.addWidget(self.numbers)
        row = QHBoxLayout()
        load = QPushButton("Загрузить список из TXT…")
        load.clicked.connect(self.load_numbers)
        row.addWidget(load)
        self.count = QLabel("Чисел: 0")
        row.addWidget(self.count)
        row.addStretch()
        form.addLayout(row)
        self.source = self.path_row(form, "Откуда:")
        self.target = self.path_row(form, "Куда:")
        row = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItem("Файлы и папки", "all")
        self.kind.addItem("Только папки", "folders")
        self.kind.addItem("Только файлы", "files")
        row.addWidget(self.kind)
        search = QPushButton("Найти совпадения")
        search.clicked.connect(self.search)
        row.addWidget(search)
        row.addStretch()
        form.addLayout(row)
        layout.addWidget(self.inputs)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Выбор", "Имя", "Тип", "Числа", "Результат"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 55)
        self.table.setColumnWidth(2, 75)
        layout.addWidget(self.table, 1)
        self.summary = QLabel("Укажите папки и выполните поиск.")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.summary)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        row = QHBoxLayout()
        self.copy_button = QPushButton("Копировать выбранное")
        self.move_button = QPushButton("Переместить выбранное…")
        self.copy_button.clicked.connect(lambda: self.execute(False))
        self.move_button.clicked.connect(lambda: self.execute(True))
        row.addWidget(self.copy_button)
        row.addWidget(self.move_button)
        row.addStretch()
        layout.addLayout(row)
        note = QLabel("Без перезаписи • Проверка SHA-256 • Символические ссылки и junction не поддерживаются")
        note.setWordWrap(True)
        layout.addWidget(note)
        for edit in (self.source, self.target):
            edit.textChanged.connect(self.invalidate)
        self.numbers.textChanged.connect(self.invalidate)
        self.kind.currentIndexChanged.connect(self.invalidate)
        self.invalidate()

    def path_row(self, layout, caption):
        row = QHBoxLayout()
        row.addWidget(QLabel(caption))
        edit = QLineEdit()
        row.addWidget(edit)
        button = QPushButton("Обзор…")
        button.clicked.connect(lambda: self.choose_folder(edit))
        row.addWidget(button)
        layout.addLayout(row)
        return edit

    def choose_folder(self, edit):
        path = QFileDialog.getExistingDirectory(self, "Выберите папку", edit.text())
        if path:
            edit.setText(path)

    def load_numbers(self):
        name, _ = QFileDialog.getOpenFileName(self, "Список чисел", "", "Текст (*.txt);;Все файлы (*)")
        if name:
            try:
                data = Path(name).read_bytes()
                try:
                    text = data.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = data.decode("cp1251")
                self.numbers.setPlainText(text)
            except OSError as error:
                self.error(str(error))

    def invalidate(self, *_):
        self.plan = None
        self.matches = []
        self.table.setRowCount(0)
        self.count.setText(f"Уникальных чисел: {len(parse_numbers(self.numbers.toPlainText()))}")
        self.summary.setText("Параметры изменены. Выполните поиск совпадений.")
        self.update_buttons()

    def update_buttons(self):
        enabled = self.plan is not None and bool(self.matches) and self.worker is None
        self.copy_button.setEnabled(enabled)
        self.move_button.setEnabled(enabled)

    def start_worker(self, action, receiver):
        self.inputs.setEnabled(False)
        self.table.setEnabled(False)
        self.worker = Worker(action, self)
        self.worker.result.connect(receiver)
        self.worker.failed.connect(self.error)
        self.worker.progress.connect(self.show_progress)
        self.worker.finished.connect(self.worker_finished)
        self.update_buttons()
        self.worker.start()

    def worker_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.inputs.setEnabled(True)
        self.table.setEnabled(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.update_buttons()

    def error(self, message):
        self.summary.setText(message)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Не удалось выполнить операцию")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        box.exec()

    def search(self):
        if not self.source.text().strip() or not self.target.text().strip():
            self.error("Укажите исходную и целевую папки.")
            return
        source = Path(self.source.text().strip())
        target = Path(self.target.text().strip())
        numbers = parse_numbers(self.numbers.toPlainText())
        kind = self.kind.currentData()
        self.invalidate()
        self.progress.setRange(0, 0)
        self.summary.setText("Поиск совпадений…")

        def receive(matches):
            self.plan = (source.resolve(), target.resolve())
            self.matches = matches
            self.table.setRowCount(len(matches))
            for row, match in enumerate(matches):
                check = QTableWidgetItem()
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                check.setCheckState(Qt.CheckState.Unchecked if match.conflict else Qt.CheckState.Checked)
                if match.conflict:
                    check.setFlags(Qt.ItemFlag.NoItemFlags)
                self.table.setItem(row, 0, check)
                values = [match.path.name, "Папка" if match.path.is_dir() else "Файл",
                          ", ".join(match.numbers), "Имя уже занято" if match.conflict else "Готово"]
                for column, value in enumerate(values, 1):
                    cell = QTableWidgetItem(value)
                    cell.setToolTip(value)
                    self.table.setItem(row, column, cell)
            hits = {number for match in matches for number in match.numbers}
            missing = [number for number in numbers if number not in hits]
            self.summary.setText(
                f"Найдено объектов: {len(matches)}. Конфликтов: {sum(m.conflict for m in matches)}. "
                f"Без совпадений: {', '.join(missing) if missing else 'нет'}."
            )

        self.start_worker(lambda _: scan(source, target, numbers, kind), receive)

    def show_progress(self, row, status):
        self.table.item(row, 4).setText(status)
        self.table.item(row, 4).setToolTip(status)
        self.progress.setValue(self.progress.value() + 1)

    def execute(self, move):
        if self.plan is None:
            return
        selected = [(row, match) for row, match in enumerate(self.matches)
                    if self.table.item(row, 0).checkState() == Qt.CheckState.Checked]
        if not selected:
            self.error("Отметьте хотя бы один объект.")
            return
        source, target = self.plan
        if move:
            box = QMessageBox(self)
            box.setWindowTitle("Подтвердите перемещение")
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText(f"Переместить объектов: {len(selected)}?\nИз: {source}\nВ: {target}\n\n"
                        "После проверки копии исходники будут удалены. "
                        "Не изменяйте выбранные файлы до завершения операции.")
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            box.setDefaultButton(QMessageBox.StandardButton.No)
            if box.exec() != QMessageBox.StandardButton.Yes:
                return
        self.plan = None  # Повторная операция требует нового поиска.
        self.progress.setRange(0, len(selected))
        self.progress.setValue(0)
        self.summary.setText("Выполняется перенос и проверка содержимого. Не изменяйте исходные файлы.")

        def action(report):
            counts = {"ok": 0, "skip": 0, "error": 0}
            for row, match in selected:
                try:
                    status = transfer(match, source, target, move)
                    counts["skip" if status.startswith("Пропущено") else "ok"] += 1
                except Exception as error:
                    status = f"Ошибка: {error}"
                    counts["error"] += 1
                report(row, status)
            return counts

        def receive(counts):
            self.summary.setText(
                f"Завершено. Успешно: {counts['ok']}; пропущено: {counts['skip']}; "
                f"ошибок: {counts['error']}. Подробности — в таблице. Для новой операции повторите поиск."
            )

        self.start_worker(action, receive)

    def closeEvent(self, event):
        if self.worker is not None:
            QMessageBox.information(self, "Операция выполняется", "Дождитесь завершения операции перед закрытием.")
            event.ignore()
        else:
            event.accept()
