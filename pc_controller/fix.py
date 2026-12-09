import re

with open('swamn_control_center.py', 'r', encoding='utf-8') as f:
    content = f.read()

idx_start = content.find('self.m_detection = MetricCard("Detection", "unknown", "model idle")')
idx_end = content.find('    # ── Dataset page ─────────────────────────────────────────────────────────')

if idx_start == -1 or idx_end == -1:
    print('Anchors not found!')
    exit(1)

correct_code = """self.m_detection = MetricCard("Detection", "unknown", "model idle")
        self.m_gps       = MetricCard("GPS", "--", "waiting")
        self.m_path      = MetricCard("Path", "0", "waypoints")
        self.m_mode      = MetricCard("Mode", "manual", "standby")
        for m in [self.m_detection, self.m_gps, self.m_path, self.m_mode]: mrow.addWidget(m)
        lo.addLayout(mrow)

        # Main two-column area
        main = QHBoxLayout(); main.setSpacing(14)

        # Camera feed
        cam_card, cam_lo = card("Camera Feed  (ESP32-CAM → /capture)")
        self.camera_view = QLabel("Press ▶ Camera to start live polling.")
        self.camera_view.setAlignment(Qt.AlignCenter); self.camera_view.setMinimumHeight(290)
        self.camera_view.setStyleSheet(f"background:#05070b;border:1px solid {BORDER};border-radius:8px;color:{DIM};")
        cam_lo.addWidget(self.camera_view, 1)
        self.detection_readout = small_label("Detector: idle")
        cam_lo.addWidget(self.detection_readout)
        self.avoid_toggle = QCheckBox("Camera avoidance active during REPLAY")
        self.avoid_toggle.setChecked(True); cam_lo.addWidget(self.avoid_toggle)
        main.addWidget(cam_card, 2)

        # Right column
        right = QVBoxLayout(); right.setSpacing(10)

        # Hidden motor-speed state used by WASD/arrow steering.
        fallback_speed = int(self.cfg.get("manual_speed", 40))
        left_speed = int(self.cfg.get("manual_speed_left", fallback_speed))
        right_speed = int(self.cfg.get("manual_speed_right", fallback_speed))
        self.speed_slider_left = QSlider(Qt.Horizontal, self)
        self.speed_slider_left.setRange(10, 90)
        self.speed_slider_left.setValue(left_speed)
        self.speed_slider_left.hide()
        self.speed_slider_right = QSlider(Qt.Horizontal, self)
        self.speed_slider_right.setRange(10, 90)
        self.speed_slider_right.setValue(right_speed)
        self.speed_slider_right.hide()
        self.speed_slider = self.speed_slider_left

        # Net winch
        nc, nl = card("Net Winch  (Net ESP32 → /net?cmd=…)")

        # Row 1: Both-servo sequence buttons
        nl.addWidget(small_label("Both servos (sequential — one at a time):", DIM))
        nr1 = QHBoxLayout()
        be  = QPushButton("↕ Expand Both");    be.setObjectName("success")
        bc  = QPushButton("↕ Contract Both");  bc.setObjectName("warn")
        bs  = QPushButton("■ Stop");           bs.setObjectName("danger")
        nr1.addWidget(be); nr1.addWidget(bc); nr1.addWidget(bs)
        nl.addLayout(nr1)

        # Row 2: Individual servo buttons
        nl.addWidget(small_label("Individual servo (one servo only, 5 s):", DIM))
        nr2 = QHBoxLayout()
        be1 = QPushButton("↑ S1 Expand");   be1.setObjectName("success")
        bc1 = QPushButton("↓ S1 Contract"); bc1.setObjectName("warn")
        be2 = QPushButton("↑ S2 Expand");   be2.setObjectName("success")
        bc2 = QPushButton("↓ S2 Contract"); bc2.setObjectName("warn")
        nr2.addWidget(be1); nr2.addWidget(bc1); nr2.addWidget(be2); nr2.addWidget(bc2)
        nl.addLayout(nr2)

        nl.addWidget(small_label("ESP manages its own 5 s timer — one button click fires the sequence.", DIM))

        # Wire up both-servo buttons (click, not hold)
        be.clicked.connect(lambda: self._send_net_cmd("expand"))
        bc.clicked.connect(lambda: self._send_net_cmd("contract"))
        bs.clicked.connect(lambda: self._send_net_cmd("stop"))

        # Wire up individual servo buttons
        be1.clicked.connect(lambda: self._send_net_cmd("expand1"))
        bc1.clicked.connect(lambda: self._send_net_cmd("contract1"))
        be2.clicked.connect(lambda: self._send_net_cmd("expand2"))
        bc2.clicked.connect(lambda: self._send_net_cmd("contract2"))

        right.addWidget(nc)

        # Return to Home (RTH)
        rc_card, rc_layout = card("Home & Return-to-Home (Motor ESP32)")
        rc_layout.addWidget(small_label(
            "Set Home to the current GPS position, or trigger the boat to return automatically.\\n"
            "If the PC disconnects for 60s, the boat will return to Home autonomously.", DIM))
        
        home_row = QHBoxLayout()
        b_set_home = QPushButton("🏠  Set Home Here")
        b_set_home.setObjectName("primary")
        b_set_home.clicked.connect(self._set_home_here)
        
        b_trigger_rth = QPushButton("⬆  Return to Home")
        b_trigger_rth.setObjectName("warn")
        b_trigger_rth.clicked.connect(lambda: self._set_mode(MODE_RTH))
        
        b_cancel_rth = QPushButton("✖  Cancel RTH")
        b_cancel_rth.setObjectName("danger")
        b_cancel_rth.clicked.connect(self._cancel_rth)
        
        home_row.addWidget(b_set_home)
        home_row.addWidget(b_trigger_rth)
        home_row.addWidget(b_cancel_rth)
        home_row.addStretch()
        rc_layout.addLayout(home_row)
        
        self.home_lbl = small_label(f"Current Home: {self.home_point[0]:.6f}, {self.home_point[1]:.6f}" if self.home_point else "Current Home: Not Set", TEXT)
        rc_layout.addWidget(self.home_lbl)
        right.addWidget(rc_card)

        # Path quick controls
        pc, pl = card("Path Actions  (GPS ESP8266)")
        pr = QHBoxLayout()
        blp = QPushButton("Load Path from Bot"); blp.clicked.connect(self.load_path_from_bot)
        bsp = QPushButton("Save Path to PC"); bsp.setObjectName("success"); bsp.clicked.connect(self.save_path_to_pc)
        bcp = QPushButton("Clear Bot Path"); bcp.setObjectName("danger"); bcp.clicked.connect(self.clear_path)
        pr.addWidget(blp); pr.addWidget(bsp); pr.addWidget(bcp)
        pl.addLayout(pr)
        self._path_quick_info = small_label("No path loaded.")
        pl.addWidget(self._path_quick_info)
        right.addWidget(pc)

        main.addLayout(right, 1)
        lo.addLayout(main, 1)

        # Log
        self.log_box = QTextEdit(); self.log_box.setReadOnly(True); self.log_box.setFixedHeight(78)
        lo.addWidget(self.log_box)
        return page

    # ── Path Manager page ────────────────────────────────────────────────────
    def _page_path(self):
        page = QWidget(); lo = QVBoxLayout(page)
        lo.setContentsMargins(22, 18, 22, 14); lo.setSpacing(14)
        lo.addWidget(section_label("Waypoint & Path Manager"))
        lo.addWidget(small_label(
            "Create routes by dropping waypoints at your current GPS location or entering them manually. "
            "You can also record a path by driving in RECORD mode, and save/load paths to PC."
        ))

        # Row 1: Replay settings
        sc, sl = card("Replay Settings")
        row = QHBoxLayout()
        self.auto_speed  = QSpinBox();       self.auto_speed.setRange(10,70);  self.auto_speed.setValue(int(self.cfg["auto_speed"]));          self.auto_speed.setSuffix(" %")
        self.wp_radius   = QDoubleSpinBox(); self.wp_radius.setRange(1.0,20.0); self.wp_radius.setValue(float(self.cfg["waypoint_radius_m"])); self.wp_radius.setSuffix(" m"); self.wp_radius.setSingleStep(0.5)
        self.avoid_speed = QSpinBox();       self.avoid_speed.setRange(10,80); self.avoid_speed.setValue(int(self.cfg["avoidance_speed"]));     self.avoid_speed.setSuffix(" %")
        self.avoid_secs  = QDoubleSpinBox(); self.avoid_secs.setRange(0.5,8.0); self.avoid_secs.setValue(float(self.cfg["avoidance_turn_s"])); self.avoid_secs.setSuffix(" s"); self.avoid_secs.setSingleStep(0.5)
        for lbl, w in [("Auto speed", self.auto_speed), ("WP radius", self.wp_radius),
                        ("Avoid speed", self.avoid_speed), ("Avoid turn", self.avoid_secs)]:
            row.addWidget(small_label(lbl)); row.addWidget(w)
        row.addStretch(); sl.addLayout(row)
        lo.addWidget(sc)

        # Row 2: Waypoint Editor Actions
        wc, wl = card("Waypoint Editor")
        wr1 = QHBoxLayout()
        b_add_gps = QPushButton("📍 Add Current GPS")
        b_add_gps.setObjectName("primary")
        b_add_gps.clicked.connect(self._wp_add_gps)
        b_add_man = QPushButton("✏ Add Manual (Lat, Lon)")
        b_add_man.clicked.connect(self._wp_add_manual)
        
        b_mv_up = QPushButton("⬆ Move Up")
        b_mv_up.clicked.connect(self._wp_move_up)
        b_mv_dn = QPushButton("⬇ Move Down")
        b_mv_dn.clicked.connect(self._wp_move_down)
        b_del = QPushButton("🗑 Delete Selected")
        b_del.setObjectName("danger")
        b_del.clicked.connect(self._wp_delete)
        b_set_home = QPushButton("🏠 Set Selected as Home")
        b_set_home.setObjectName("warn")
        b_set_home.clicked.connect(self._wp_set_home)
        
        for b in [b_add_gps, b_add_man, b_mv_up, b_mv_dn, b_del, b_set_home]: wr1.addWidget(b)
        wr1.addStretch(); wl.addLayout(wr1)
        lo.addWidget(wc)

        # Row 3: Path Actions & Saved Paths
        ac, al = card("Path File Actions & Replay")
        br = QHBoxLayout()
        for txt, slot, obj in [
            ("📡 Load from Bot",           self.load_path_from_bot,                  ""),
            ("💾 Save Path to PC",         self.save_path_to_pc,                     "success"),
            ("📂 Load Path from PC",       self.load_path_from_pc,                   ""),
            ("▶ Start Replay",             lambda: self._set_mode(MODE_REPLAY),      "primary"),
            ("■ Stop Replay",              lambda: self._set_mode(MODE_MANUAL),      "danger"),
            ("🗑 Clear Bot Path",          self.clear_path,                          "danger"),
        ]:
            b = QPushButton(txt)
            if obj: b.setObjectName(obj)
            b.clicked.connect(slot); br.addWidget(b)
        br.addStretch(); al.addLayout(br)
        
        sp_top = QHBoxLayout()
        self._path_combo = QComboBox()
        self._path_combo.setMinimumWidth(300)
        sp_top.addWidget(small_label("Saved Paths: "))
        sp_top.addWidget(self._path_combo, 1)
        b_load_sel = QPushButton("📂 Load Selected"); b_load_sel.clicked.connect(self._load_selected_path)
        b_del_sel  = QPushButton("🗑 Delete"); b_del_sel.setObjectName("danger"); b_del_sel.clicked.connect(self._delete_selected_path)
        b_refresh  = QPushButton("🔄 Refresh"); b_refresh.clicked.connect(self._refresh_saved_paths)
        sp_top.addWidget(b_load_sel); sp_top.addWidget(b_del_sel); sp_top.addWidget(b_refresh)
        al.addLayout(sp_top)
        lo.addWidget(ac)

        # Row 4: Waypoint table
        self.path_table = QTableWidget(0, 4)
        self.path_table.setHorizontalHeaderLabels(["#", "Latitude", "Longitude", "Dist to next (m)"])
        self.path_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.path_table.setSelectionBehavior(QTableWidget.SelectRows)
        lo.addWidget(self.path_table, 1)
        self.path_info = small_label("No path loaded.")
        lo.addWidget(self.path_info)

        QTimer.singleShot(500, self._refresh_saved_paths)
        return page
"""

new_content = content[:idx_start] + correct_code + '\n' + content[idx_end:]
with open('swamn_control_center.py', 'w', encoding='utf-8') as f:
    f.write(new_content)
print('Fixed file.')
