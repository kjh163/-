import os
import threading
import datetime
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem,
    QPushButton, QLabel, QFileDialog, QMessageBox, QDialog, QDialogButtonBox,
)
from PyQt5.QtCore import Qt, pyqtSignal
from .manager import WaveformModelManager


MODEL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")


class WaveformModelUI(QWidget):
    """波形模型训练UI（嵌入式组件）"""

    sample_added = pyqtSignal(dict)
    sample_error = pyqtSignal(str)
    train_done = pyqtSignal(str)
    train_error = pyqtSignal(str)
    model_loaded = pyqtSignal(str)

    def __init__(self, manager: WaveformModelManager):
        super().__init__()
        self.manager = manager
        self._current_model_path = None  # 当前加载的模型文件路径
        self._auto_save_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "fit_model.json"
        )

        self.sample_added.connect(self._on_sample_added)
        self.sample_error.connect(self._on_sample_error)
        self.train_done.connect(self._on_train_done)
        self.train_error.connect(self._on_train_error)
        self.model_loaded.connect(self._on_model_loaded)

        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)

        # 第一行：训练 + 导入 + 批量导入 + 删除样本
        btn_row = QHBoxLayout()
        btn_row.setSpacing(3)

        self.train_btn = QPushButton("训练模型")
        self.train_btn.setFixedHeight(22)
        self.train_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2e36;
                border: 1px solid #363b44;
                border-radius: 3px;
                color: #a8adb5;
                font-size: 11px;
                font-weight: bold;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: #e8b44a; color: #e8b44a; }
            QPushButton:disabled { background-color: #1e2128; border-color: #2d323a; color: #4a4f57; }
        """)
        self.train_btn.clicked.connect(self._train)
        btn_row.addWidget(self.train_btn)

        self.import_btn = QPushButton("导入CSV")
        self.import_btn.setFixedSize(70, 22)
        self.import_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2e36;
                border: 1px solid #363b44;
                border-radius: 3px;
                color: #a8adb5;
                font-size: 11px;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: #e8b44a; color: #e8b44a; }
        """)
        self.import_btn.clicked.connect(self._import_csv)
        btn_row.addWidget(self.import_btn)

        self.batch_import_btn = QPushButton("批量导入")
        self.batch_import_btn.setFixedSize(70, 22)
        self.batch_import_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2e36;
                border: 1px solid #363b44;
                border-radius: 3px;
                color: #a8adb5;
                font-size: 11px;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: #e8b44a; color: #e8b44a; }
        """)
        self.batch_import_btn.clicked.connect(self._batch_import_csv)
        btn_row.addWidget(self.batch_import_btn)

        self.delete_btn = QPushButton("删除样本")
        self.delete_btn.setFixedSize(70, 22)
        self.delete_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2e36;
                border: 1px solid #363b44;
                border-radius: 3px;
                color: #a8adb5;
                font-size: 11px;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: #ff6b6b; color: #ff6b6b; }
        """)
        self.delete_btn.clicked.connect(self._delete_sample)
        btn_row.addWidget(self.delete_btn)

        layout.addLayout(btn_row)

        layout.addSpacing(2)

        # 第二行：模型管理
        mgmt_row = QHBoxLayout()
        mgmt_row.setSpacing(3)

        self.cont_train_btn = QPushButton("⊕ 继续训练")
        self.cont_train_btn.setFixedHeight(22)
        self.cont_train_btn.setStyleSheet("""
            QPushButton {
                background-color: #1e2a3a;
                border: 1px solid #3a5a7a;
                border-radius: 3px;
                color: #88b8e8;
                font-size: 11px;
                font-weight: bold;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: #6a9aca; color: #a0d0f0; }
        """)
        self.cont_train_btn.clicked.connect(self._continue_training)
        mgmt_row.addWidget(self.cont_train_btn)

        self.save_btn = QPushButton("💾 保存")
        self.save_btn.setFixedHeight(22)
        self.save_btn.setStyleSheet("""
            QPushButton {
                background-color: #1e2a1e;
                border: 1px solid #3a5a3a;
                border-radius: 3px;
                color: #8bc88b;
                font-size: 11px;
                font-weight: bold;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: #6aaa6a; color: #a0d8a0; }
        """)
        self.save_btn.clicked.connect(self._save_model)
        mgmt_row.addWidget(self.save_btn)

        self.load_btn = QPushButton("📂 加载")
        self.load_btn.setFixedHeight(22)
        self.load_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2a1e;
                border: 1px solid #5a5a3a;
                border-radius: 3px;
                color: #c8c888;
                font-size: 11px;
                font-weight: bold;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: #9a9a6a; color: #e0e0a0; }
        """)
        self.load_btn.clicked.connect(self._load_model)
        mgmt_row.addWidget(self.load_btn)

        self.manage_btn = QPushButton("📋 管理")
        self.manage_btn.setFixedHeight(22)
        self.manage_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2e36;
                border: 1px solid #363b44;
                border-radius: 3px;
                color: #a8adb5;
                font-size: 11px;
                font-weight: bold;
                padding: 2px 8px;
            }
            QPushButton:hover { border-color: #e8b44a; color: #e8b44a; }
        """)
        self.manage_btn.clicked.connect(self._manage_models)
        mgmt_row.addWidget(self.manage_btn)

        layout.addLayout(mgmt_row)

        layout.addSpacing(4)

        # 训练样本列表
        self.sample_list = QListWidget()
        self.sample_list.setMinimumHeight(70)
        self.sample_list.setStyleSheet("""
            QListWidget {
                background-color: #1a1d23;
                border: 1px solid #2d323a;
                border-radius: 3px;
                color: #c0c5ce;
                font-size: 10px;
            }
            QListWidget::item { padding: 2px 4px; }
            QListWidget::item:selected { background-color: #3d3520; color: #e8b44a; }
        """)
        layout.addWidget(self.sample_list)

        # 模型名称标签
        self.model_name_label = QLabel("")
        self.model_name_label.setFixedHeight(16)
        self.model_name_label.setStyleSheet("color: #8bc88b; font-size: 9px;")
        layout.addWidget(self.model_name_label)

        # 状态标签
        self.status_label = QLabel("未训练")
        self.status_label.setFixedHeight(16)
        self.status_label.setStyleSheet("color: #5a5f67; font-size: 10px;")
        layout.addWidget(self.status_label)

    # ==================== 样本管理 ====================

    def add_sample(self, freq_hz, dist_data, voice_data):
        """添加训练样本（外部调用）"""
        self.train_btn.setEnabled(False)
        self.status_label.setText(f"正在拟合 {freq_hz/1000:.1f}kHz 数据...")

        def _worker():
            try:
                summary = self.manager.add_sample(freq_hz, dist_data, voice_data)
                self.sample_added.emit(summary)
            except Exception as e:
                self.sample_error.emit(str(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_sample_added(self, summary):
        self.train_btn.setEnabled(True)
        freq = summary['freq_hz'] / 1000.0
        r2 = summary['r_squared']
        period = summary['period']
        peak = summary['peak_voltage']
        valley = summary['valley_voltage']
        self.sample_list.addItem(f"{freq:.1f}kHz  T={period:.1f}cm  峰={peak:.1f}  谷={valley:.1f}  R2={r2:.4f}")
        self.status_label.setText(f"已添加 {freq:.1f}kHz 样本 (周期={period:.1f}cm)")
        self.manager.trained = False

    def _on_sample_error(self, msg):
        self.train_btn.setEnabled(True)
        self.status_label.setText(f"拟合失败: {msg}")

    def _delete_sample(self):
        row = self.sample_list.currentRow()
        if row >= 0:
            self.sample_list.takeItem(row)
            if row < len(self.manager.samples):
                self.manager.samples.pop(row)
                self.manager.trained = False
            self.status_label.setText(f"已删除，剩余 {self.manager.sample_count} 个样本")

    # ==================== 训练 ====================

    def _train(self):
        if self.manager.sample_count == 0:
            QMessageBox.warning(self, "提示", "没有样本，请先导入或添加训练样本")
            return

        if self.manager.sample_count < 2:
            QMessageBox.warning(self, "提示", "至少需要 2 个不同频率的样本才能训练")
            return

        self.train_btn.setEnabled(False)
        self.status_label.setText("正在训练模型...")

        def _worker():
            try:
                self.manager.train()
                self.train_done.emit(f"训练完成，{self.manager.sample_count} 个样本")
            except Exception as e:
                self.train_error.emit(str(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_train_done(self, msg):
        self.train_btn.setEnabled(True)
        if self.manager.peak_voltage is not None:
            peak = self.manager.peak_voltage
            valley = self.manager.valley_voltage
            self.status_label.setText(f"训练完成 | 峰值={peak:.1f}dB 谷值={valley:.1f}dB | {msg}")
        else:
            self.status_label.setText(msg)
        self._refresh_list()

    def _on_train_error(self, msg):
        self.train_btn.setEnabled(True)
        self.status_label.setText(f"训练失败: {msg}")

    # ==================== 继续训练 ====================

    def _continue_training(self):
        """从已保存的模型继续添加样本和训练"""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择要继续训练的模型", MODEL_DIR if os.path.exists(MODEL_DIR) else "",
            "JSON文件 (*.json);;所有文件 (*)"
        )
        if not file_path:
            return

        try:
            self.manager.load_from(file_path)
            self._current_model_path = file_path
            self.model_name_label.setText(f"已加载: {os.path.basename(file_path)}")
            self.status_label.setText(f"模型已加载 ({self.manager.sample_count}个样本, {'已训练' if self.manager.trained else '未训练'})")
            self._refresh_list()
            QMessageBox.information(self, "继续训练",
                f"已加载模型: {os.path.basename(file_path)}\n"
                f"样本数: {self.manager.sample_count}\n"
                f"状态: {'已训练' if self.manager.trained else '未训练'}\n\n"
                f"现在可以继续添加新样本或直接训练。")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"加载模型失败: {e}")

    # ==================== 模型保存/加载/删除/管理 ====================

    def _save_model(self):
        """弹出保存对话框，用户选择是否保存及保存路径"""
        reply = QMessageBox.question(
            self, "保存模型",
            "是否保存当前训练好的拟合模型？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
        )
        if reply != QMessageBox.Yes:
            self.status_label.setText("取消保存")
            return

        os.makedirs(MODEL_DIR, exist_ok=True)
        default_name = datetime.datetime.now().strftime("model_%Y%m%d_%H%M%S.json")
        file_path, _ = QFileDialog.getSaveFileName(
            self, "保存模型", os.path.join(MODEL_DIR, default_name),
            "JSON文件 (*.json);;所有文件 (*)"
        )
        if not file_path:
            self.status_label.setText("取消保存")
            return

        try:
            name = self.manager.save_to(file_path)
            self._current_model_path = file_path
            self.model_name_label.setText(f"已保存: {name}")
            self.status_label.setText(f"模型已保存 → {name}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存模型失败: {e}")

    def _load_model(self):
        """加载已保存的模型"""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "加载模型", MODEL_DIR if os.path.exists(MODEL_DIR) else "",
            "JSON文件 (*.json);;所有文件 (*)"
        )
        if not file_path:
            return

        try:
            name = self.manager.load_from(file_path)
            self._current_model_path = file_path
            self.model_name_label.setText(f"已加载: {name}")
            self.status_label.setText(f"模型已加载 ({self.manager.sample_count}个样本)")
            self._refresh_list()
        except Exception as e:
            QMessageBox.critical(self, "错误", f"加载模型失败: {e}")

    def _manage_models(self):
        """打开模型管理对话框（列表 + 删除）"""
        dlg = QDialog(self)
        dlg.setWindowTitle("管理已保存的模型")
        dlg.setMinimumSize(500, 350)
        dlg.setStyleSheet("""
            QDialog {
                background-color: #1a1d23;
                color: #c0c5ce;
            }
            QListWidget {
                background-color: #22262e;
                border: 1px solid #2d323a;
                border-radius: 4px;
                color: #c0c5ce;
                font-size: 11px;
            }
            QListWidget::item { padding: 4px 8px; }
            QListWidget::item:selected { background-color: #3d3520; color: #e8b44a; }
            QPushButton {
                background-color: #2a2e36;
                border: 1px solid #363b44;
                border-radius: 3px;
                color: #c0c5ce;
                font-size: 11px;
                padding: 4px 12px;
            }
            QPushButton:hover { border-color: #e8b44a; }
            QLabel { color: #a8adb5; font-size: 11px; }
        """)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # 标题
        title = QLabel("已保存的模型文件")
        title.setStyleSheet("color: #e8b44a; font-size: 13px; font-weight: bold;")
        layout.addWidget(title)

        # 模型列表
        list_widget = QListWidget()
        models = WaveformModelManager.list_saved_models(MODEL_DIR)
        if not models:
            list_widget.addItem("（没有已保存的模型）")
        for m in models:
            item = QListWidgetItem(f"{m['name']}")
            item.setToolTip(f"路径: {m['path']}\n大小: {m['size']}\n时间: {m['mtime']}")
            list_widget.addItem(item)
        layout.addWidget(list_widget)

        # 信息标签
        info_label = QLabel(f"共 {len(models)} 个模型  |  目录: {MODEL_DIR}")
        layout.addWidget(info_label)

        # 按钮行
        btn_box = QHBoxLayout()
        btn_box.setSpacing(6)

        def _delete_selected():
            row = list_widget.currentRow()
            if row < 0 or row >= len(models):
                QMessageBox.warning(dlg, "提示", "请先选择一个模型")
                return
            m = models[row]
            reply = QMessageBox.question(dlg, "确认删除",
                f"确定要删除模型 \"{m['name']}\" 吗？\n\n大小: {m['size']}\n时间: {m['mtime']}",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply == QMessageBox.Yes:
                if WaveformModelManager.delete_model(m['path']):
                    list_widget.takeItem(row)
                    models.pop(row)
                    info_label.setText(f"共 {len(models)} 个模型  |  目录: {MODEL_DIR}")
                    QMessageBox.information(dlg, "完成", f"已删除: {m['name']}")

        def _load_selected():
            row = list_widget.currentRow()
            if row < 0 or row >= len(models):
                QMessageBox.warning(dlg, "提示", "请先选择一个模型")
                return
            m = models[row]
            try:
                self.manager.load_from(m['path'])
                self._current_model_path = m['path']
                self.model_name_label.setText(f"已加载: {m['name']}")
                self.status_label.setText(f"模型已加载 ({self.manager.sample_count}个样本)")
                self._refresh_list()
                dlg.accept()
            except Exception as e:
                QMessageBox.critical(dlg, "错误", f"加载失败: {e}")

        delete_btn = QPushButton("🗑 删除选中")
        delete_btn.clicked.connect(_delete_selected)
        btn_box.addWidget(delete_btn)

        load_btn = QPushButton("📂 加载选中")
        load_btn.clicked.connect(_load_selected)
        btn_box.addWidget(load_btn)

        btn_box.addStretch()

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dlg.reject)
        btn_box.addWidget(close_btn)

        layout.addLayout(btn_box)

        dlg.exec_()

    def _on_model_loaded(self, msg):
        self.model_name_label.setText(msg)

    # ==================== 导入CSV ====================

    def _import_csv(self):
        """从CSV文件导入训练样本"""
        from PyQt5.QtWidgets import QInputDialog
        import numpy as np

        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择CSV数据文件", "", "CSV文件 (*.csv);;所有文件 (*)"
        )
        if not file_path:
            return

        freq_khz, ok = QInputDialog.getDouble(
            self, "输入频率", "该数据对应的声波频率 (kHz):", 4.0, 0.1, 100.0, 1
        )
        if not ok:
            return

        try:
            data = np.loadtxt(file_path, delimiter=',', skiprows=1, encoding='utf-8')
            dist = data[:, 0]
            voice = data[:, 1]
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取CSV失败: {e}")
            return

        if len(dist) < 10:
            QMessageBox.warning(self, "警告", "数据点不足，需要至少 10 个点")
            return

        freq_hz = freq_khz * 1000.0
        self.add_sample(freq_hz, dist, voice)

    def _batch_import_csv(self):
        """批量导入多个CSV文件，使用同一频率"""
        from PyQt5.QtWidgets import QInputDialog
        import numpy as np

        file_paths, _ = QFileDialog.getOpenFileNames(
            self, "批量选择CSV数据文件（同一频率）", "",
            "CSV文件 (*.csv);;所有文件 (*)"
        )
        if not file_paths:
            return

        freq_khz, ok = QInputDialog.getDouble(
            self, "输入频率",
            f"已选择 {len(file_paths)} 个文件，请输入统一的声波频率 (kHz):",
            4.0, 0.1, 100.0, 1
        )
        if not ok:
            return

        freq_hz = freq_khz * 1000.0
        success, skipped = 0, 0

        for file_path in file_paths:
            try:
                data = np.loadtxt(file_path, delimiter=',', skiprows=1, encoding='utf-8')
                dist = data[:, 0]
                voice = data[:, 1]
                if len(dist) < 10:
                    skipped += 1
                    continue
                self.add_sample(freq_hz, dist, voice)
                success += 1
            except Exception:
                skipped += 1

        QMessageBox.information(
            self, "批量导入完成",
            f"成功导入: {success} 个\n跳过: {skipped} 个\n频率: {freq_khz:.1f} kHz"
        )

    # ==================== UI 刷新 ====================

    def _refresh_list(self):
        self.sample_list.clear()
        for s in self.manager.get_samples_summary():
            freq = s['freq_hz'] / 1000.0
            r2 = s['r_squared']
            period = s['period']
            peak = s['peak_voltage']
            valley = s['valley_voltage']
            self.sample_list.addItem(f"{freq:.1f}kHz  T={period:.1f}cm  峰={peak:.1f}  谷={valley:.1f}  R2={r2:.4f}")
