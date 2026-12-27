from core.theme import palette_text
import os
import sys
import threading
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QListWidget,
    QPushButton, QLabel, QFileDialog, QMessageBox,
    QFrame, QSizePolicy, QProgressBar
)
from PyQt5.QtCore import Qt, pyqtSignal, QTimer
from .manager import RAGManager

print("[rag/ui.py] 模块已加载", file=sys.stderr, flush=True)


class CollapsibleSection(QWidget):
    """可折叠面板"""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self._expanded = False

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

        # 标题栏
        self._header = QPushButton(f"  ▶ {title}")
        self._header.setStyleSheet(palette_text("""
            QPushButton {
                background-color: @surface@;
                border: 1px solid @surface@;
                border-radius: 4px;
                color: @carbon@;
                font-size: 12px;
                font-weight:bold;
                text-align: left;
                padding: 6px 10px;
            }
            QPushButton:hover { background-color: @hover@; }
        """))
        self._header.clicked.connect(self._toggle)
        self._layout.addWidget(self._header)

        # 内容区域
        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(10, 10, 10, 10)
        self._content_layout.setSpacing(8)
        self._content.setVisible(False)
        self._layout.addWidget(self._content)

        self._title = title

    def content_layout(self):
        return self._content_layout

    def _toggle(self):
        self._expanded = not self._expanded
        self._content.setVisible(self._expanded)
        arrow = "▼" if self._expanded else "▶"
        self._header.setText(f"  {arrow} {self._title}")


class RAGManagerUI(QWidget):
    add_done = pyqtSignal(str, int)
    add_error = pyqtSignal(str)
    batch_done = pyqtSignal(int, object)
    progress = pyqtSignal(int, int)  # current, total

    def __init__(self, rag_manager: RAGManager):
        super().__init__()
        self.rag_manager = rag_manager
        self.add_done.connect(self._on_add_done)
        self.add_error.connect(self._on_add_error)
        self.batch_done.connect(self._on_batch_done)
        self.progress.connect(self._on_progress)
        self._pending_file = ""
        self.setup_ui()

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 可折叠区域
        self._section = CollapsibleSection("知识库管理")
        main_layout.addWidget(self._section)

        content = self._section.content_layout()
        content.setSpacing(4)
        content.setContentsMargins(6, 6, 6, 6)

        # ── 状态提示条 ──
        self.status_label = QLabel("")
        self.status_label.setFixedHeight(18)
        self.status_label.setStyleSheet(palette_text("color: @muted@; font-size: 10px;"))
        content.addWidget(self.status_label)

        # ── 进度条 ──
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(12)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        content.addWidget(self.progress_bar)

        # ── 文档列表 ──
        self.doc_list = QListWidget()
        self.doc_list.setMinimumHeight(30)
        self.doc_list.setMaximumHeight(30)
        self.doc_list.setStyleSheet(palette_text("""
            QListWidget {
                background-color: @field@;
                border: 1px solid @border@;
                border-radius: 3px;
                color: @muted@;
                font-size: 10px;
            }
            QListWidget::item { padding: 2px 4px; }
            QListWidget::item:selected { background-color: @surface@; color: @carbon@; }
        """))
        content.addWidget(self.doc_list)
        content.addSpacing(18)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)

        self.load_all_btn = QPushButton(" 一键加载文档")
        self.load_all_btn.setFixedHeight(24)
        self.load_all_btn.setMinimumWidth(90)
        self.load_all_btn.setCursor(Qt.PointingHandCursor)
        self.load_all_btn.setStyleSheet(palette_text("""
            QPushButton {
                background-color: @surface@;
                border: 1px solid @carbon@;
                border-radius: 3px;
                color: @carbon@;
                font-size: 11px;
                font-weight:bold;
                padding: 2px 8px;
            }
            QPushButton:hover { background-color: @hover@; }
            QPushButton:disabled { background-color: @field@; border-color: @border@; color: @border@; }
        """))
        self.load_all_btn.clicked.connect(self._load_all_from_dataset)
        btn_row.addWidget(self.load_all_btn)
        btn_row.addStretch()

        self.add_btn = QPushButton("添加文档")
        self.add_btn.setFixedSize(65, 24)
        self.add_btn.setStyleSheet(palette_text("""
            QPushButton {
                background-color: @surface@;
                border: 1px solid @border@;
                border-radius: 3px;
                color: @muted@;
                font-size: 11px;
                font-weight:bold;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: @carbon@; color: @carbon@; }
        """))
        self.add_btn.clicked.connect(self._add_document)
        btn_row.addWidget(self.add_btn)
        btn_row.addStretch()

        self.delete_btn = QPushButton("删除文档")
        self.delete_btn.setFixedSize(65, 24)
        self.delete_btn.setStyleSheet(palette_text("""
            QPushButton {
                background-color: @surface@;
                border: 1px solid @border@;
                border-radius: 3px;
                color: @muted@;
                font-size: 11px;
                font-weight:bold;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: @attention@; color: @attention@; }
        """))
        self.delete_btn.clicked.connect(self._delete_document)
        btn_row.addWidget(self.delete_btn)

        content.addLayout(btn_row)

        self._update_dataset_info()
        self._refresh_doc_list()

    def _refresh_doc_list(self):
        """从 registry 刷新已加载文档列表"""
        self.doc_list.clear()
        if self.rag_manager.doc_registry:
            for entry in self.rag_manager.doc_registry:
                name = os.path.basename(entry['path'])
                self.doc_list.addItem(f"{name}  [{entry['type']}]")
            self.doc_list.setMaximumHeight(max(30, min(120, len(self.rag_manager.doc_registry) * 22)))
            self.status_label.setText(f"已加载 {len(self.rag_manager.doc_registry)} 个文档（下次启动自动引用）")
        else:
            self.doc_list.setMaximumHeight(30)
            self._update_dataset_info()

    def _add_document(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择文档", "",
            "PDF文件 (*.pdf);;JSONL文件 (*.jsonl);;所有文件 (*)"
        )

        if file_path:
            if file_path.endswith('.pdf'):
                doc_type = 'pdf'
            elif file_path.endswith('.jsonl'):
                doc_type = 'jsonl'
            else:
                QMessageBox.warning(self, "错误", "不支持的文件类型")
                return

            # 检查是否需要移动到 dataset 文件夹
            dataset_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dataset")
            file_name = os.path.basename(file_path)
            target_path = os.path.join(dataset_dir, file_name)

            # 如果文件不在 dataset 文件夹中，移动它
            if os.path.normpath(os.path.dirname(file_path)) != os.path.normpath(dataset_dir):
                try:
                    import shutil
                    os.makedirs(dataset_dir, exist_ok=True)
                    shutil.move(file_path, target_path)
                    file_path = target_path
                except Exception as e:
                    QMessageBox.warning(self, "警告", f"移动文件失败: {e}")

            self._pending_file = file_path
            self.add_btn.setEnabled(False)
            self.load_all_btn.setEnabled(False)
            self.status_label.setText("正在处理文档（首次加载模型可能需要几秒）...")

            # 在主线程初始化模型（避免 daemon 线程使用 PyTorch/FAISS 导致闪退）
            try:
                self.rag_manager._init_components()
            except Exception as e:
                self.add_btn.setEnabled(True)
                self.load_all_btn.setEnabled(True)
                QMessageBox.critical(self, "错误", f"模型加载失败：{e}")
                self.status_label.setText("模型加载失败")
                return

            def _worker():
                try:
                    count = self.rag_manager.add_document(file_path, doc_type)
                    self.add_done.emit(file_path, count)
                except Exception as e:
                    self.add_error.emit(str(e))

            threading.Thread(target=_worker, daemon=True).start()

    def _on_add_done(self, file_path, count):
        self.add_btn.setEnabled(True)
        self.load_all_btn.setEnabled(True)
        name = os.path.basename(file_path)
        self.doc_list.addItem(f"{name} ({count}个片段)")
        self.doc_list.setMaximumHeight(max(30, min(120, self.doc_list.count() * 22)))
        self.status_label.setText(f"已添加：{name}（已保存，下次启动自动引用）")

    def _on_add_error(self, error_msg):
        self.add_btn.setEnabled(True)
        QMessageBox.critical(self, "错误", f"添加文档失败：{error_msg}")
        self.status_label.setText("添加失败")

    def _delete_document(self):
        current_item = self.doc_list.currentItem()
        if current_item:
            row = self.doc_list.currentRow()
            # 从 registry 中移除
            if row < len(self.rag_manager.doc_registry):
                entry = self.rag_manager.doc_registry[row]
                self.rag_manager.remove_document(entry['path'])
            self.doc_list.takeItem(row)
            self.doc_list.setMaximumHeight(max(30, min(120, self.doc_list.count() * 22)))
            self.status_label.setText(f"已删除（需重新加载索引以清除向量）")

    def _update_dataset_info(self):
        """显示初始状态"""
        if self.rag_manager.doc_registry:
            self.status_label.setText(f"已加载 {len(self.rag_manager.doc_registry)} 个文档（下次启动自动引用）")
        else:
            dataset_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dataset")
            if os.path.exists(dataset_dir):
                files = [f for f in os.listdir(dataset_dir) if f.endswith(('.pdf', '.jsonl'))]
                if files:
                    self.status_label.setText(f"dataset 目录：{len(files)} 个文档，点击「一键加载」导入")
                else:
                    self.status_label.setText("dataset 目录为空，请放入 PDF/JSONL 文件")
            else:
                self.status_label.setText("dataset 目录不存在")

    def _load_all_from_dataset(self):
        dataset_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dataset")
        if not os.path.exists(dataset_dir):
            QMessageBox.warning(self, "错误", "dataset 目录不存在")
            return

        files = [f for f in os.listdir(dataset_dir) if f.endswith(('.pdf', '.jsonl'))]
        if not files:
            QMessageBox.information(self, "提示", "dataset 目录中没有 PDF/JSONL 文件")
            return

        # 跳过已注册的文档
        registered_paths = {d['path'] for d in self.rag_manager.doc_registry}
        new_files = []
        skipped = 0
        for f in files:
            fpath = os.path.abspath(os.path.join(dataset_dir, f))
            if fpath in registered_paths:
                skipped += 1
            else:
                new_files.append(f)

        if not new_files:
            QMessageBox.information(self, "提示",
                f"所有 {len(files)} 个文档已加载，无需重复导入。\n"
                f"如需重建索引，请先删除再重新加载。")
            return

        if skipped > 0:
            reply = QMessageBox.question(self, "确认",
                f"共 {len(files)} 个文件，其中 {skipped} 个已加载，将导入 {len(new_files)} 个新文件。继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if reply != QMessageBox.Yes:
                return
            files = new_files

        self.load_all_btn.setEnabled(False)
        self.add_btn.setEnabled(False)
        self.status_label.setText(f"正在加载 {len(files)} 个文档（首次需要几秒）...")
        self.progress_bar.setValue(0)
        self.progress_bar.show()

        # 在主线程初始化模型（避免 daemon 线程使用 PyTorch/FAISS 导致闪退）
        try:
            self.rag_manager._init_components()
        except Exception as e:
            self.load_all_btn.setEnabled(True)
            self.add_btn.setEnabled(True)
            QMessageBox.critical(self, "错误", f"模型加载失败：{e}")
            self.status_label.setText("模型加载失败")
            return

        def _worker():
            print(f"[UI] 一键加载开始: {len(files)} 个文件", file=sys.stderr, flush=True)
            total_files = len(files)
            total = 0
            loaded_files = []
            errors = []
            for i, f in enumerate(files):
                fpath = os.path.join(dataset_dir, f)
                doc_type = 'pdf' if f.endswith('.pdf') else 'jsonl'
                print(f"[UI] 处理文件: {f}", file=sys.stderr, flush=True)
                # 发射进度：0% ~ 90% 留给文件处理，最后 10% 留给保存索引
                self.progress.emit(i, total_files)
                try:
                    count = self.rag_manager.add_document(fpath, doc_type, save=False)
                    print(f"[UI]   完成: {count} 个片段", file=sys.stderr, flush=True)
                    total += count
                    loaded_files.append(f)
                except Exception as e:
                    print(f"[UI]   失败: {e}", file=sys.stderr, flush=True)
                    errors.append(f"{f}: {e}")
            print("[UI] 保存索引...", file=sys.stderr, flush=True)
            self.progress.emit(total_files, total_files)
            try:
                self.rag_manager._save_index()
                print("[UI] 索引保存完成", file=sys.stderr, flush=True)
            except Exception as e:
                print(f"[UI] 保存索引失败: {e}", file=sys.stderr, flush=True)
                errors.append(f"保存索引失败: {e}")
            if errors:
                self.add_error.emit("\n".join(errors))
            print(f"[UI] 一键加载完成: {total} 个片段", file=sys.stderr, flush=True)
            self.batch_done.emit(total, loaded_files)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_progress(self, current, total):
        pct = int(current / total * 90) if total > 0 else 0
        self.progress_bar.setValue(pct)

    def _on_batch_done(self, total, loaded_files):
        self.load_all_btn.setEnabled(True)
        self.add_btn.setEnabled(True)
        self.doc_list.clear()
        for f in loaded_files:
            self.doc_list.addItem(f)
        self.doc_list.setMaximumHeight(max(30, min(120, len(loaded_files) * 22)))
        self.status_label.setText(f"已加载 {len(loaded_files)} 个文档，共 {total} 个片段（已保存，下次启动自动引用）")
        self.progress_bar.hide()