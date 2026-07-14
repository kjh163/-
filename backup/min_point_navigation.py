"""
极小值点导航功能 — 完整备份
=============================
从 core/main_window.py 移出的"寻找极小值点"功能。
如需恢复: git apply backup/min_point_feature.patch
如需重新删除: git apply -R backup/min_point_feature.patch

包含: UI 按钮、状态变量、全部导航方法、小车移动控制、到达检测
"""

# ════════════════════════════════════════════════════════════════
# 1. 状态变量声明 — __init__ 中，row_clear 之后
# ════════════════════════════════════════════════════════════════

STATE_VARS = r"""
        self._min_points_list = []          # 所有极小值点位置(cm)
        self._current_min_index = -1        # 当前选中的极小值点索引
        self._arrived_at_current = False    # 是否已到达当前极小值点
        self._move_direction = 1            # 移动方向 1=前进 0=后退
        self._stopped_at_cm = None          # 精确停靠位置(cm)

        # 小车移动到极小值点
        self._move_target_cm = None         # 目标距离(cm)
        self._move_start_time = 0.0         # 移动开始时间
        self._move_timer = QTimer(self)
        self._move_timer.timeout.connect(self._check_move_arrival)
        self._move_timer.setInterval(100)   # 每100ms检查一次

        # 实测极小值点（操作者手动记录）
        self._measured_min_points = {}      # {index: [reading_mm, ...]}
"""

# ════════════════════════════════════════════════════════════════
# 2. UI 按钮 — row_clear 之后, 退出登录按钮之前
# ════════════════════════════════════════════════════════════════

UI_BUTTONS = r'''
        # 寻找极小值点 + 上一个/下一个
        row6 = QHBoxLayout()
        row6.setSpacing(4)

        self.find_min_btn = QPushButton("寻找极小值点")
        self.find_min_btn.setMinimumHeight(28)
        self.find_min_btn.setStyleSheet("""
            QPushButton {
                background-color: #1e2a3a;
                border: 1px solid #4a6a9a;
                color: #a0c0e0;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover { border-color: #c0d0f0; color: #c0d0f0; }
        """)
        self.find_min_btn.clicked.connect(self._find_min_point)
        row6.addWidget(self.find_min_btn)
        ctrl_layout.addLayout(row6)

        row7 = QHBoxLayout()
        row7.setSpacing(4)

        self.prev_min_btn = QPushButton("后退到上一个")
        self.prev_min_btn.setMinimumHeight(26)
        self.prev_min_btn.clicked.connect(self._prev_min_point)
        row7.addWidget(self.prev_min_btn)

        self.next_min_btn = QPushButton("前进到下一个")
        self.next_min_btn.setMinimumHeight(26)
        self.next_min_btn.clicked.connect(self._next_min_point)
        row7.addWidget(self.next_min_btn)

        self.show_min_btn = QPushButton("查看极小值点")
        self.show_min_btn.setMinimumHeight(26)
        self.show_min_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a3520;
                border: 1px solid #e8b44a;
                color: #e8b44a;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover { border-color: #ffcc66; color: #ffcc66; }
        """)
        self.show_min_btn.clicked.connect(self._show_min_points)
        row7.addWidget(self.show_min_btn)

        ctrl_layout.addLayout(row7)
'''

# ════════════════════════════════════════════════════════════════
# 3. 隐藏输入框 — min_table 之后, param_min_row.addStretch 之前
# ════════════════════════════════════════════════════════════════

HIDDEN_INPUT = r'''
        # 隐藏的输入框，供内部逻辑使用
        self.min_point_input = QDoubleSpinBox()
        self.min_point_input.setRange(0.0, 999.9)
        self.min_point_input.setDecimals(1)
        self.min_point_input.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.min_point_input.hide()
'''

# ════════════════════════════════════════════════════════════════
# 4. 全部方法 — 在 "# ═══ 极小值点定位 ═══" 区域
# ════════════════════════════════════════════════════════════════

FIND_MIN_POINT = r'''
    def _find_min_point(self):
        """寻找极小值点：优先从拟合曲线找，否则从原始数据中找所有谷底，定位最近的一个"""
        import numpy as np
        from scipy import signal as scipy_signal

        if len(self.distance_data) < 5:
            self.chat_display.append("[系统] 数据点不足，至少需要5个点")
            return

        if self.fit_result and self.fit_result.get('plot_x') and len(self.fit_result['plot_x']) >= 5:
            plot_x = np.array(self.fit_result['plot_x'])
            plot_y = np.array(self.fit_result['plot_y'])
            source = "拟合曲线"
        else:
            plot_x = np.array(self.distance_data)
            plot_y = np.array(self.voice_data)
            source = "原始数据"

        if len(plot_x) < 5:
            self.chat_display.append("[系统] 数据不足")
            return

        valley_idx, _ = scipy_signal.find_peaks(-plot_y, distance=5)
        if len(valley_idx) == 0:
            self.chat_display.append("[系统] 未检测到极小值点")
            return

        y_mid = (plot_y.max() + plot_y.min()) / 2.0
        amp_keep = plot_y[valley_idx] < y_mid
        valley_idx = valley_idx[amp_keep]
        removed_amp = np.sum(~amp_keep)
        if len(valley_idx) == 0:
            self.chat_display.append("[系统] 候选谷底均未通过振幅验证（声压偏高）")
            return

        valley_x = plot_x[valley_idx]

        if len(valley_x) >= 3:
            gaps = np.diff(valley_x)
            median_gap = np.median(gaps)
            keep = np.ones(len(valley_x), dtype=bool)
            for i in range(len(valley_x)):
                left_ok = True
                if i > 0:
                    left_ok = 0.4 < gaps[i-1] / median_gap < 2.5
                right_ok = True
                if i < len(gaps):
                    right_ok = 0.4 < gaps[i] / median_gap < 2.5
                if not left_ok and not right_ok:
                    keep[i] = False
                elif (i == 0 and not right_ok and gaps[i] > median_gap * 2.0) or \
                     (i == len(valley_x) - 1 and not left_ok and gaps[i-1] > median_gap * 2.0):
                    keep[i] = False
            removed_gap = len(valley_x) - np.sum(keep)
            valley_x = valley_x[keep]
            if removed_gap > 0 or removed_amp > 0:
                total_removed = removed_amp + removed_gap
                self.chat_display.append(
                    f"[系统] 剔除 {total_removed} 个异常谷底 "
                    f"(振幅{removed_amp}+间隔{removed_gap}, 中位间隔={median_gap:.2f}cm)")

        self._min_points_list = sorted(valley_x)
        current_dist = self._last_distance_cm
        nearest_idx = int(np.argmin(np.abs(np.array(self._min_points_list) - current_dist)))
        self._current_min_index = nearest_idx
        self._update_min_point_display()

        if hasattr(self, 'min_point_input'):
            self._min_point_readings = []

        self.chat_display.append(
            f"[操作] 从{source}找到 {len(self._min_points_list)} 个极小值点，"
            f"当前第 {nearest_idx+1} 个，距离={self._min_points_list[nearest_idx]:.2f}cm")
        self._draw_chart(show_markers=True)
        self._move_direction = 1
'''

UPDATE_DISPLAY = r'''
    def _update_min_point_display(self):
        """更新极小值点读数输入框 + 前4个极小值点表格"""
        if self._current_min_index < 0 or self._current_min_index >= len(self._min_points_list):
            return
        min_cm = self._min_points_list[self._current_min_index]
        try:
            init_read = float(self.init_read_input.text())
        except (ValueError, AttributeError):
            init_read = 121.70
        min_mm = min_cm * 10.0 + init_read
        if hasattr(self, 'min_point_input'):
            self.min_point_input.setValue(round(min_mm, 1))
        self._refresh_min_table(init_read)
        self.chat_display.append(
            f"[极小值] 位置={min_mm:.1f}mm (距离{min_cm:.2f}cm + 初始读数{init_read:.1f}mm)")
'''

REFRESH_TABLE = r'''
    def _refresh_min_table(self, init_read=None):
        """刷新极小值点表格：显示前4个预测值作为placeholder，实测值需手动输入"""
        if not hasattr(self, 'min_table'):
            return
        if init_read is None:
            try:
                init_read = float(self.init_read_input.text())
            except (ValueError, AttributeError):
                init_read = 121.70
        pts = getattr(self, '_min_points_list', [])
        measured = getattr(self, '_measured_min_points', {})
        for i in range(4):
            if i in measured and measured[i]:
                val = measured[i][-1]
            elif i < len(pts):
                val = round(pts[i] * 10.0 + init_read, 1)
            else:
                self.min_table.item(1, i).setText("")
                continue
            self.min_table.item(1, i).setText(f"{val:.1f}")
'''

SHOW_MIN_POINTS = r'''
    def _show_min_points(self):
        """查看极小值点：显示最近一次检测到的极小值点位置和读数，刷新表格和图表"""
        if not self._min_points_list:
            self.chat_display.append("[查看] 尚未检测极小值点，请先点击「寻找极小值点」")
            return
        try:
            init_read = float(self.init_read_input.text())
        except (ValueError, AttributeError):
            init_read = 121.70
        self._refresh_min_table(init_read)
        lines = [f"[查看] 最近检测到 {len(self._min_points_list)} 个极小值点:"]
        for i, cm in enumerate(self._min_points_list):
            mm_val = round(cm * 10.0 + init_read, 1)
            measured = getattr(self, '_measured_min_points', {})
            meas_str = ""
            if i in measured and measured[i]:
                meas_str = f"  实测: {measured[i][-1]:.1f}mm"
            marker = " ← 当前" if i == self._current_min_index else ""
            lines.append(f"  #{i+1}: {mm_val:.1f}mm (距离{cm:.2f}cm){meas_str}{marker}")
        self.chat_display.append("\n".join(lines))
        self._draw_chart(show_markers=True)
'''

PREV_MIN_POINT = r'''
    def _prev_min_point(self):
        """上一个极小值点：往零点方向最近的一个（< 当前位置的最大值）"""
        if not self._min_points_list:
            self._find_min_point()
            return
        if not self.serial_protocol.is_connected:
            self.chat_display.append("[警告] 串口未连接，无法移动小车")
            return
        if getattr(self, '_arrived_at_current', False):
            idx = self._current_min_index
            measured = getattr(self, '_measured_min_points', {})
            if idx not in measured or not measured[idx]:
                self.chat_display.append(
                    "[提示] 当前极小值点尚未记录实测读数，可点击「记录当前读数」")
        current_cm = self._last_distance_cm
        smaller = [x for x in self._min_points_list if x < current_cm - 0.05]
        if smaller:
            target_cm = max(smaller)
        else:
            self.chat_display.append(
                f"[极小值] 已到最小极小值点，无法继续后退 (当前位置={current_cm:.2f}cm)")
            return
        self._current_min_index = self._min_points_list.index(target_cm)
        self._arrived_at_current = False
        self._update_min_point_display()
        self.chat_display.append(
            f"[极小值] 后退到上一个 → 距离={target_cm:.2f}cm (当前位置={current_cm:.2f}cm)")
        self._draw_chart(show_markers=True)
        self._move_to_target()
'''

NEXT_MIN_POINT = r'''
    def _next_min_point(self):
        """下一个极小值点：远离零点方向最近的一个（> 当前位置的最小值）"""
        if not self._min_points_list:
            self._find_min_point()
            return
        if not self.serial_protocol.is_connected:
            self.chat_display.append("[警告] 串口未连接，无法移动小车")
            return
        if getattr(self, '_arrived_at_current', False):
            idx = self._current_min_index
            measured = getattr(self, '_measured_min_points', {})
            if idx not in measured or not measured[idx]:
                self.chat_display.append(
                    "[提示] 当前极小值点尚未记录实测读数，可点击「记录当前读数」")
        current_cm = self._last_distance_cm
        larger = [x for x in self._min_points_list if x > current_cm + 0.05]
        if larger:
            target_cm = min(larger)
        else:
            self.chat_display.append(
                f"[极小值] 已到最大极小值点，无法继续前进 (当前位置={current_cm:.2f}cm)")
            return
        self._current_min_index = self._min_points_list.index(target_cm)
        self._arrived_at_current = False
        self._update_min_point_display()
        self.chat_display.append(
            f"[极小值] 前进到下一个 → 距离={target_cm:.2f}cm (当前位置={current_cm:.2f}cm)")
        self._draw_chart(show_markers=True)
        self._move_to_target()
'''

MOVE_TO_TARGET = r'''
    def _move_to_target(self):
        """控制小车移动到当前选中的极小值点（恒定速度）"""
        if self._current_min_index < 0 or self._current_min_index >= len(self._min_points_list):
            return
        if not self.serial_protocol.is_connected:
            self.chat_display.append("[极小值] 串口未连接，无法移动小车")
            return

        if self._move_target_cm is not None:
            move_age = time.time() - getattr(self, '_move_start_time', 0)
            if move_age > 0.5:
                self._move_timer.stop()
                self._send_estop()
                self.chat_display.append("[极小值] 中断当前移动，切换目标")
            else:
                self.chat_display.append("[极小值] 移动刚开始，忽略本次点击")
                return

        self._stopped_at_cm = None
        target_cm = self._min_points_list[self._current_min_index]
        current_cm = self._last_distance_cm

        if current_cm < 0.1:
            self.chat_display.append(
                f"[警告] 当前位置({current_cm:.2f}cm)异常，无法移动。"
                "请确认串口已连接并正在接收数据。")
            return
        if target_cm < 0:
            self.chat_display.append(
                f"[警告] 目标位置({target_cm:.2f}cm)超出范围，无法移动")
            return

        direction = 1 if target_cm > current_cm else 0

        try:
            if direction == 1 and self._display_mm() >= 500.0:
                self.chat_display.append("[限位] 已到达500mm边界，禁止前进")
                return
        except Exception as e:
            self.chat_display.append(f"[限位] 检查异常: {e}")

        speed = self.speed_input.value()
        self._move_target_cm = target_cm
        self._move_direction = direction
        self._dir_value = direction
        self._update_dir_btn()
        self._move_start_time = time.time()
        self._move_last_data_cm = current_cm
        self._arrived_at_current = False
        self._odo_reset_done = False
        self._zero_dialog_shown = False

        self.chat_display.append(
            f"[极小值] 移动小车: {current_cm:.2f}cm → {target_cm:.2f}cm "
            f"(方向={'前进' if direction else '后退'}, 速度={speed})")

        self._send_control(direction)
        self._move_timer.start()
'''

CHECK_ARRIVAL = r'''
    def _check_move_arrival(self):
        """检查小车是否到达目标极小值点"""
        if self._move_target_cm is None:
            self._move_timer.stop()
            return

        current_cm = self._last_distance_cm
        diff = abs(current_cm - self._move_target_cm)
        elapsed = time.time() - getattr(self, '_move_start_time', time.time())

        self._draw_chart(show_markers=True)

        if elapsed < 0.3:
            return

        last_data = getattr(self, '_move_last_data_cm', current_cm)
        if abs(current_cm - last_data) < 0.02 and elapsed > 3:
            self.chat_display.append(f"[极小值] 数据停滞({elapsed:.0f}s)，急停")
            self._move_timer.stop()
            self._move_target_cm = None
            self._send_estop()
            return
        if abs(current_cm - last_data) >= 0.02:
            self._move_last_data_cm = current_cm

        if elapsed > 20:
            self.chat_display.append("[极小值] 移动超时，急停")
            self._move_timer.stop()
            self._move_target_cm = None
            self._send_estop()
            return

        if diff < 0.5:
            self.chat_display.append(
                f"[极小值] 到达目标 {self._move_target_cm:.2f}cm "
                f"(偏差{diff*10:.1f}mm, 耗时{elapsed:.1f}s)")
            self._move_timer.stop()
            self._send_estop()
            self._sync_position(self._move_target_cm)
            self._stopped_at_cm = self._move_target_cm
            self._move_target_cm = None
            self._arrived_at_current = True
            self._update_min_point_display()
            self._draw_chart(show_markers=True)
'''

# ════════════════════════════════════════════════════════════════
# 5. _draw_chart 中的标记代码（旧的）
# ════════════════════════════════════════════════════════════════

DRAW_CHART_MARKERS = r'''
        # 标注预测极小值点（谷底）—— 绿色倒三角
        if self._min_points_list:
            min_pts_mm = np.array(self._min_points_list) * 10.0 + init_reading
            if self.fit_result and self.fit_result.get('plot_y'):
                plot_x_full = np.array(self.fit_result['plot_x']) * 10.0 + init_reading
                plot_y_full = np.array(self.fit_result['plot_y'])
                min_y_vals = np.interp(min_pts_mm, plot_x_full, plot_y_full)
            else:
                min_y_vals = np.interp(min_pts_mm, mx, my)
            self.ax.scatter(min_pts_mm, min_y_vals, c='#4ae85a', s=50, marker='v',
                           zorder=7, label=f'预测极小值({len(min_pts_mm)})')
            # 高亮目标极小值点（金色=移动中，红色=已到达）
            if 0 <= self._current_min_index < len(min_pts_mm):
                cur_x = min_pts_mm[self._current_min_index]
                cur_y = min_y_vals[self._current_min_index]
                arrived = getattr(self, '_arrived_at_current', False)
                color = '#ff4444' if arrived else '#ffdd57'
                edge = '#ff8888' if arrived else '#fff'
                label = '目标极小值(已到达)' if arrived else '目标极小值'
                self.ax.scatter([cur_x], [cur_y],
                               c=color, s=120, marker='v', edgecolors=edge, linewidths=1,
                               zorder=8, label=label)

        # 标注实测极小值点 —— 红色圆点
        measured = getattr(self, '_measured_min_points', {})
        if measured:
            all_measured_x = []
            for idx, readings in measured.items():
                if idx < len(self._min_points_list):
                    for r in readings:
                        all_measured_x.append(r)
            if all_measured_x:
                all_measured_x = np.array(all_measured_x)
                if self.fit_result and self.fit_result.get('plot_y'):
                    all_measured_y = np.interp(all_measured_x, plot_x_full, plot_y_full)
                else:
                    all_measured_y = np.interp(all_measured_x, mx, my)
                self.ax.scatter(all_measured_x, all_measured_y, c='#ff4444', s=70, marker='o',
                               zorder=9, label=f'实测极小值({len(all_measured_x)})',
                               edgecolors='#ff8888', linewidths=1)
'''

# ════════════════════════════════════════════════════════════════
# 6. 恢复说明
# ════════════════════════════════════════════════════════════════
#
# 方式一（git patch，推荐）：
#   cd D:\3
#   git apply backup/min_point_feature.patch        # 恢复
#   git apply -R backup/min_point_feature.patch     # 再次删除
#
# 方式二（手动复制）：
#   将以上各段代码按注释指示的位置粘贴回 core/main_window.py
#
# 注意：
#   - min_point_input (QDoubleSpinBox) 需同时恢复
#   - _start_measurement 中需加回导航终止逻辑
#   - _handle_serial_data 中 active 条件需加回 _move_target_cm
#   - closeEvent 中需加回 _move_timer.stop()
#   - _clear_data 中需加回 _stopped_at_cm/_current_min_index 清理
#   - AI plan executor 中需加回 find/prev/next_min_point 路由
