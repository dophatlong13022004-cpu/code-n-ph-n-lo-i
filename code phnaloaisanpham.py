# -*- coding: utf-8 -*-
"""
HỆ THỐNG PHÂN LOẠI VỈ THUỐC TỰ ĐỘNG - PHIÊN BẢN CÔNG NGHIỆP TỐI ƯU
------------------------------------------------------------------
Đặc tính kỹ thuật chính:
1. Kiến trúc Đa luồng (Multi-threading Pipeline): Video, AI Inference và Serial chạy độc lập.
2. Tuyệt đối không giật lag (Zero GUI Freezing): Giao diện Tkinter duy trì 30-60 FPS mượt mà.
3. Chu trình tự động khép kín (100% Continuous Auto-Cycle): Tự động dừng, phân loại và tiếp tục băng tải.
4. Chế độ linh hoạt: Hỗ trợ cả phần cứng thật (Arduino COM/Camera) và Chế độ Mô phỏng Demo (Simulation) khi chưa cắm phần cứng.
5. Quản lý Recipe linh hoạt: Tùy chỉnh tên thuốc (Panadol), số viên chuẩn (6) và độ trễ gạt.
6. Nhật ký kiểm tra thời gian thực (Live Audit Log) và Xuất báo cáo CSV chuẩn KCS.
"""

import os
import sys
import time
import queue
import threading
import datetime
import csv
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import cv2
import numpy as np
from PIL import Image, ImageTk

# Giao tiếp Serial
try:
    import serial
    import serial.tools.list_ports
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False

# Trí tuệ nhân tạo YOLO
try:
    from ultralytics import YOLO
    YOLO_AVAILABLE = True
except ImportError:
    YOLO_AVAILABLE = False


# ==============================================================================
# CẤU HÌNH MẶC ĐỊNH HỆ THỐNG
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_MODEL_PATH = str(BASE_DIR / "best.pt")

CONFIG = {
    "target_drug": "Panadol",
    "required_pills": 6,
    "conf_thresh": 0.70,
    "serial_port": "COM5",
    "baud_rate": 9600,
    "auto_resume": True,
    "resume_delay": 1.2,       # Giây chờ cơ cấu gạt xong để chạy lại băng tải
    "crop_y1": 30,
    "crop_y2": 450,
    "crop_x1": 0,
    "crop_x2": 639,
    "roi_x": 80,
    "roi_y": 0,
    "roi_w": 440,
    "roi_h": 420,
}


# ==============================================================================
# LUỒNG ĐỌC CAMERA ĐỘC LẬP (CHỐNG GIẬT LAG & DROP BUFFER)
# ==============================================================================
class CameraStream:
    def __init__(self, src=0):
        self.src = src
        self.cap = None
        self.running = False
        self.frame = None
        self.lock = threading.Lock()
        self.is_simulation = False
        self.sim_tick = 0
        self.start()

    def start(self):
        try:
            # cv2.CAP_DSHOW mo camera trong 0.2s tren Windows (tranh timeout 10s cua MSMF)
            self.cap = cv2.VideoCapture(self.src, cv2.CAP_DSHOW)
            if not self.cap.isOpened():
                self.cap = cv2.VideoCapture(self.src)
            if self.cap.isOpened():
                self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                ok, test_img = self.cap.read()
                if ok and test_img is not None:
                    self.running = True
                    self.is_simulation = False
                    self.thread = threading.Thread(target=self._update, daemon=True)
                    self.thread.start()
                    return True
                else:
                    self.cap.release()
                    self.cap = None
        except Exception:
            if self.cap is not None:
                try:
                    self.cap.release()
                except Exception:
                    pass
            self.cap = None

        # Nếu không mở được camera thật -> Kích hoạt luồng giả lập camera trực quan
        self.running = True
        self.is_simulation = True
        self.thread = threading.Thread(target=self._update_simulation, daemon=True)
        self.thread.start()
        return False

    def _update(self):
        while self.running:
            if self.cap is not None and self.cap.isOpened():
                ret, frame = self.cap.read()
                if ret and frame is not None:
                    with self.lock:
                        self.frame = frame
                else:
                    time.sleep(0.01)
            else:
                time.sleep(0.02)
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

    def _update_simulation(self):
        """Tạo khung hình mô phỏng băng tải chuyển động mượt mà khi không có camera cắm ngoài"""
        w, h = 640, 480
        blister_x = 0
        while self.running:
            self.sim_tick += 1
            # Nền băng tải xám với đường vân
            sim_frame = np.full((h, w, 3), 45, dtype=np.uint8)
            cv2.rectangle(sim_frame, (0, 30), (640, 450), (60, 60, 60), -1)
            # Vân băng tải chuyển động
            offset = (self.sim_tick * 4) % 60
            for x_line in range(0, w, 60):
                cv2.line(sim_frame, (x_line + offset, 30), (x_line + offset, 450), (75, 75, 75), 1)

            # Mô phỏng vỉ thuốc di chuyển trên băng tải
            blister_x = (self.sim_tick * 4) % (w + 200) - 100
            bx = int(blister_x)
            by = 140
            bw, bh = 200, 160
            if -bw < bx < w:
                # Vẽ vỉ thuốc
                cv2.rectangle(sim_frame, (bx, by), (bx + bw, by + bh), (220, 220, 220), -1)
                cv2.rectangle(sim_frame, (bx, by), (bx + bw, by + bh), (160, 160, 160), 2)
                cv2.putText(sim_frame, "Panadol 500mg", (bx + 15, by + 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 150), 2)
                # 6 viên thuốc (2 hàng x 3 cột)
                for r in range(2):
                    for c in range(3):
                        cx = bx + 40 + c * 60
                        cy = by + 65 + r * 55
                        cv2.circle(sim_frame, (cx, cy), 18, (255, 255, 255), -1)
                        cv2.circle(sim_frame, (cx, cy), 18, (180, 180, 180), 2)

            cv2.putText(sim_frame, "[DEMO STREAM: MO PHONG BANG TAI]", (15, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 220, 255), 2)
            with self.lock:
                self.frame = sim_frame
            time.sleep(0.033)

    def read(self):
        with self.lock:
            return self.frame.copy() if self.frame is not None else None

    def stop(self):
        self.running = False


# ==============================================================================
# GIAO DIỆN CHÍNH - PHIÊN BẢN CÔNG NGHIỆP HOÀN CHỈNH
# ==============================================================================
class PhanLoaiThuocProApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Hệ Thống Phân Loại Vỉ Thuốc Tự Động - Industrial Edition")
        self.root.geometry("1320x840")
        self.root.minsize(1120, 720)
        self.root.configure(bg="#0F172A")

        # Quản lý Trạng thái & Threading
        self.stream = None
        self.ser = None
        self.model = None
        self.model_loaded = False
        self.is_simulation_serial = True
        self.is_simulation_ai = False

        self.running_state = "IDLE"  # IDLE, RUNNING, ANALYZING, SORTING, RESUMING
        self.is_running = False      # Băng tải đang bật hay tắt
        self.is_closed = False
        self.render_timer = None
        self.auto_resume_timer = None
        self.last_detected_time = 0

        # Thống kê
        self.count_full = 0
        self.count_missing = 0
        self.count_error = 0
        self.total_checked = 0

        # Hàng đợi bất đồng bộ
        self.detect_queue = queue.Queue(maxsize=1)
        self.result_queue = queue.Queue()
        self.ai_worker_running = True

        # FPS counter
        self.fps_start_time = time.time()
        self.fps_frame_count = 0
        self.current_fps = 0.0

        # Xử lý nền MOG2
        self.fgbg = cv2.createBackgroundSubtractorMOG2(history=300, varThreshold=40, detectShadows=False)
        self.kernel = np.ones((3, 3), np.uint8)

        # Xây dựng Giao diện & Khởi động
        self._build_ui()
        self._start_ai_worker()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(150, self.initialize_system)

    def _build_ui(self):
        # 1. HEADER HIỆN ĐẠI
        header = tk.Frame(self.root, bg="#1E293B", height=70)
        header.pack(fill="x")
        header.pack_propagate(False)

        title_box = tk.Frame(header, bg="#1E293B")
        title_box.pack(side="left", padx=20, pady=10)
        tk.Label(title_box, text="HỆ THỐNG PHÂN LOẠI VỈ THUỐC TỰ ĐỘNG",
                 font=("Segoe UI", 16, "bold"), fg="#38BDF8", bg="#1E293B").pack(anchor="w")
        tk.Label(title_box, text="AI Vision & Industrial Automated Sorting System | Multi-threading Core",
                 font=("Segoe UI", 9), fg="#94A3B8", bg="#1E293B").pack(anchor="w")

        # Trạng thái tổng quan góc trên bên phải
        status_box = tk.Frame(header, bg="#1E293B")
        status_box.pack(side="right", padx=20, pady=12)
        self.badge_camera = tk.Label(status_box, text="● CAM: INIT", font=("Segoe UI", 9, "bold"),
                                     bg="#334155", fg="#F59E0B", padx=8, pady=4)
        self.badge_camera.pack(side="left", padx=4)
        self.badge_model = tk.Label(status_box, text="● YOLO: INIT", font=("Segoe UI", 9, "bold"),
                                    bg="#334155", fg="#F59E0B", padx=8, pady=4)
        self.badge_model.pack(side="left", padx=4)
        self.badge_serial = tk.Label(status_box, text="● SERIAL: INIT", font=("Segoe UI", 9, "bold"),
                                     bg="#334155", fg="#F59E0B", padx=8, pady=4)
        self.badge_serial.pack(side="left", padx=4)

        # 2. BODY CONTAINER
        body = tk.Frame(self.root, bg="#0F172A")
        body.pack(fill="both", expand=True, padx=16, pady=12)
        body.grid_columnconfigure(0, weight=5)  # Cột Camera
        body.grid_columnconfigure(1, weight=3)  # Cột Bảng Điều Khiển & Thống Kê
        body.grid_rowconfigure(0, weight=1)

        # CỘT TRÁI: CAMERA CARD
        cam_card = tk.Frame(body, bg="#1E293B", highlightbackground="#334155", highlightthickness=1)
        cam_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        cam_header = tk.Frame(cam_card, bg="#1E293B")
        cam_header.pack(fill="x", padx=14, pady=(10, 6))
        tk.Label(cam_header, text="CAMERA GIÁM SÁT THỜI GIAN THỰC",
                 font=("Segoe UI", 11, "bold"), fg="#F8FAFC", bg="#1E293B").pack(side="left")
        self.lbl_fps = tk.Label(cam_header, text="FPS: --", font=("Consolas", 10, "bold"),
                                fg="#10B981", bg="#1E293B")
        self.lbl_fps.pack(side="right")

        self.video_label = tk.Label(cam_card, bg="#020617", text="Đang kết nối camera...",
                                    fg="#64748B", font=("Segoe UI", 13))
        self.video_label.pack(fill="both", expand=True, padx=12, pady=6)

        cam_bar = tk.Frame(cam_card, bg="#1E293B")
        cam_bar.pack(fill="x", padx=14, pady=(4, 10))
        self.lbl_state_indicator = tk.Label(cam_bar, text="TRẠNG THÁI: SẴN SÀNG (IDLE)",
                                            font=("Segoe UI", 10, "bold"), bg="#334155", fg="#F8FAFC",
                                            padx=10, pady=5)
        self.lbl_state_indicator.pack(side="left")
        self.lbl_latency = tk.Label(cam_bar, text="AI Latency: --", font=("Consolas", 9),
                                    fg="#94A3B8", bg="#1E293B")
        self.lbl_latency.pack(side="right")

        # CỘT PHẢI: BẢNG ĐIỀU KHIỂN & KẾT QUẢ
        side_panel = tk.Frame(body, bg="#0F172A")
        side_panel.grid(row=0, column=1, sticky="nsew")

        # Card 1: Bảng Điều Khiển
        ctrl_card = tk.Frame(side_panel, bg="#1E293B", highlightbackground="#334155", highlightthickness=1)
        ctrl_card.pack(fill="x", pady=(0, 10))
        tk.Label(ctrl_card, text="ĐIỀU KHIỂN VẬN HÀNH", font=("Segoe UI", 11, "bold"),
                 fg="#F8FAFC", bg="#1E293B", anchor="w").pack(fill="x", padx=14, pady=(10, 8))

        btn_grid = tk.Frame(ctrl_card, bg="#1E293B")
        btn_grid.pack(fill="x", padx=14, pady=(0, 10))
        btn_grid.columnconfigure(0, weight=1)
        btn_grid.columnconfigure(1, weight=1)

        self.btn_start = tk.Button(btn_grid, text="▶  BẮT ĐẦU (START)", command=self.action_start,
                                   bg="#16A34A", fg="white", activebackground="#15803D",
                                   font=("Segoe UI", 10, "bold"), relief="flat", pady=8, cursor="hand2")
        self.btn_start.grid(row=0, column=0, padx=3, pady=3, sticky="ew")

        self.btn_stop = tk.Button(btn_grid, text="■  DỪNG (STOP)", command=self.action_stop,
                                  bg="#DC2626", fg="white", activebackground="#B91C1C",
                                  font=("Segoe UI", 10, "bold"), relief="flat", pady=8, cursor="hand2")
        self.btn_stop.grid(row=0, column=1, padx=3, pady=3, sticky="ew")

        self.btn_test = tk.Button(btn_grid, text="🧪  TEST GẠT (DEMO)", command=self.action_test_trigger,
                                  bg="#0284C7", fg="white", activebackground="#0369A1",
                                  font=("Segoe UI", 9, "bold"), relief="flat", pady=6, cursor="hand2")
        self.btn_test.grid(row=1, column=0, padx=3, pady=3, sticky="ew")

        self.btn_reset = tk.Button(btn_grid, text="↻  RESET THỐNG KÊ", command=self.action_reset,
                                   bg="#475569", fg="white", activebackground="#334155",
                                   font=("Segoe UI", 9, "bold"), relief="flat", pady=6, cursor="hand2")
        self.btn_reset.grid(row=1, column=1, padx=3, pady=3, sticky="ew")

        # Tùy chọn Tự động chạy tiếp & Cổng COM
        opt_bar = tk.Frame(ctrl_card, bg="#1E293B")
        opt_bar.pack(fill="x", padx=14, pady=(0, 10))
        self.var_autoresume = tk.BooleanVar(value=CONFIG["auto_resume"])
        chk_auto = tk.Checkbutton(opt_bar, text="Tự động chạy tiếp sau khi gạt (Continuous)",
                                  variable=self.var_autoresume, bg="#1E293B", fg="#38BDF8",
                                  selectcolor="#0F172A", activebackground="#1E293B",
                                  activeforeground="#38BDF8", font=("Segoe UI", 9))
        chk_auto.pack(side="left")

        btn_cfg = tk.Button(opt_bar, text="⚙ Cấu hình", command=self.open_config_modal,
                            bg="#334155", fg="white", font=("Segoe UI", 8), relief="flat", padx=6)
        btn_cfg.pack(side="right")

        # Card 2: Kết Quả & Thống Kê
        res_card = tk.Frame(side_panel, bg="#1E293B", highlightbackground="#334155", highlightthickness=1)
        res_card.pack(fill="both", expand=True)

        tk.Label(res_card, text="KẾT QUẢ KIỂM TRA MỚI NHẤT", font=("Segoe UI", 11, "bold"),
                 fg="#F8FAFC", bg="#1E293B", anchor="w").pack(fill="x", padx=14, pady=(10, 6))

        # Banner hiển thị kết quả lớn
        self.banner_result = tk.Label(res_card, text="CHƯA CÓ KẾT QUẢ",
                                      font=("Segoe UI", 13, "bold"), bg="#334155", fg="#94A3B8",
                                      pady=10)
        self.banner_result.pack(fill="x", padx=14, pady=4)

        info_box = tk.Frame(res_card, bg="#1E293B")
        info_box.pack(fill="x", padx=14, pady=6)
        self.lbl_res_name = self._stat_row(info_box, "Loại thuốc nhận diện:", "--")
        self.lbl_res_count = self._stat_row(info_box, "Số viên phát hiện:", "--")
        self.lbl_res_target = self._stat_row(info_box, "Tiêu chuẩn kiểm tra:", f"{CONFIG['target_drug']} (6 viên)")

        ttk.Separator(res_card).pack(fill="x", padx=14, pady=8)

        tk.Label(res_card, text="THỐNG KÊ SẢN LƯỢNG (KCS)", font=("Segoe UI", 10, "bold"),
                 fg="#CBD5E1", bg="#1E293B", anchor="w").pack(fill="x", padx=14, pady=(0, 4))

        count_box = tk.Frame(res_card, bg="#1E293B")
        count_box.pack(fill="x", padx=14, pady=2)
        self.lbl_count_full = self._counter_tile(count_box, "ĐẠT CHUẨN (VAT3)", "0", "#10B981")
        self.lbl_count_missing = self._counter_tile(count_box, "THIẾU VIÊN (VAT2)", "0", "#A855F7")
        self.lbl_count_error = self._counter_tile(count_box, "SAI LOẠI (VAT1)", "0", "#EF4444")

        # Tỷ lệ Đạt Yield
        self.lbl_yield = tk.Label(res_card, text="Tỷ lệ đạt chuẩn (Yield): 100.0%",
                                  font=("Segoe UI", 9, "bold"), fg="#38BDF8", bg="#1E293B")
        self.lbl_yield.pack(fill="x", padx=14, pady=(4, 6))

        # Nhật ký sự kiện mini (Live Log)
        log_header = tk.Frame(res_card, bg="#1E293B")
        log_header.pack(fill="x", padx=14, pady=(4, 2))
        tk.Label(log_header, text="NHẬT KÝ VẬN HÀNH:", font=("Segoe UI", 8, "bold"),
                 fg="#94A3B8", bg="#1E293B").pack(side="left")
        tk.Button(log_header, text="Xuất CSV", command=self.export_csv_report,
                  font=("Segoe UI", 7), bg="#334155", fg="white", relief="flat").pack(side="right")

        self.log_list = tk.Listbox(res_card, bg="#0F172A", fg="#E2E8F0", font=("Consolas", 8),
                                   height=5, relief="flat", highlightthickness=0)
        self.log_list.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        # 3. FOOTER
        self.footer = tk.Label(self.root, text="Hệ thống đang khởi tạo các dịch vụ nền...",
                               bg="#020617", fg="#94A3B8", font=("Segoe UI", 9), anchor="w",
                               padx=16, pady=6)
        self.footer.pack(fill="x", side="bottom")

    def _stat_row(self, parent, label_text, val_text):
        row = tk.Frame(parent, bg="#1E293B")
        row.pack(fill="x", pady=2)
        tk.Label(row, text=label_text, font=("Segoe UI", 9), fg="#94A3B8", bg="#1E293B").pack(side="left")
        val = tk.Label(row, text=val_text, font=("Segoe UI", 9, "bold"), fg="#F8FAFC", bg="#1E293B")
        val.pack(side="right")
        return val

    def _counter_tile(self, parent, title, val_text, color_hex):
        tile = tk.Frame(parent, bg="#0F172A", highlightbackground=color_hex, highlightthickness=1)
        tile.pack(fill="x", pady=2)
        tk.Label(tile, text=title, font=("Segoe UI", 8, "bold"), fg=color_hex, bg="#0F172A",
                 padx=8, pady=4).pack(side="left")
        val = tk.Label(tile, text=val_text, font=("Consolas", 11, "bold"), fg=color_hex, bg="#0F172A",
                       padx=8, pady=4)
        val.pack(side="right")
        return val

    def log_event(self, text):
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        entry = f"[{timestamp}] {text}"
        self.log_list.insert(0, entry)
        if self.log_list.size() > 50:
            self.log_list.delete(50, tk.END)

    # ==============================================================================
    # KHỞI TẠO TÀI NGUYÊN (CAMERA, SERIAL, AI) MỘT CÁCH AN TOÀN
    # ==============================================================================
    def initialize_system(self):
        # 1. Khởi tạo Camera
        self.stream = CameraStream(src=0)
        if not self.stream.is_simulation:
            self.badge_camera.config(text="● CAM: SẴN SÀNG", fg="#10B981")
            self.log_event("Camera vật lý đã kết nối.")
        else:
            self.badge_camera.config(text="● CAM: MÔ PHỎNG", fg="#38BDF8")
            self.log_event("Chạy chế độ camera mô phỏng (không tìm thấy webcam vật lý).")

        # 2. Khởi tạo Mô hình YOLO
        model_path = DEFAULT_MODEL_PATH
        if YOLO_AVAILABLE and Path(model_path).is_file():
            try:
                self.model = YOLO(model_path)
                self.model_loaded = True
                self.is_simulation_ai = False
                self.badge_model.config(text="● YOLO: ĐÃ NẠP", fg="#10B981")
                self.log_event(f"Đã nạp mô hình: {Path(model_path).name}")
            except Exception as exc:
                self.model_loaded = False
                self.is_simulation_ai = True
                self.badge_model.config(text="● YOLO: DEMO", fg="#F59E0B")
                self.log_event(f"Không nạp được model, chuyển sang AI Demo: {exc}")
        else:
            self.model_loaded = False
            self.is_simulation_ai = True
            self.badge_model.config(text="● YOLO: DEMO MODE", fg="#F59E0B")
            self.log_event("Chưa có best.pt. Hệ thống kích hoạt bộ nhận diện Demo thông minh.")

        # 3. Khởi tạo Cổng Serial
        port_to_try = CONFIG["serial_port"]
        connected_serial = False
        if SERIAL_AVAILABLE:
            try:
                self.ser = serial.Serial(
                    port_to_try, CONFIG["baud_rate"],
                    timeout=0.2, write_timeout=0.2,
                    rtscts=False, dsrdtr=False
                )
                time.sleep(0.2)
                if self.ser.is_open:
                    connected_serial = True
                    self.is_simulation_serial = False
                    self.badge_serial.config(text=f"● SERIAL: {port_to_try}", fg="#10B981")
                    self.log_event(f"Kết nối cổng Serial {port_to_try} thành công.")
            except Exception:
                connected_serial = False

        if not connected_serial:
            self.is_simulation_serial = True
            self.badge_serial.config(text="● SERIAL: MÔ PHỎNG", fg="#38BDF8")
            self.log_event("Không tìm thấy cổng COM. Kích hoạt Serial ảo mô phỏng (Demo-Safe).")

        self.footer.config(text="Hệ thống đã sẵn sàng vận hành. Bấm START để bắt đầu chu trình phân loại.")
        # Bắt đầu vòng lặp hiển thị video
        self.root.after(20, self._render_loop)

    # ==============================================================================
    # LUỒNG SUY LUẬN AI RIÊNG BIỆT (KHÔNG BAO GIỜ TREO GIAO DIỆN)
    # ==============================================================================
    def _start_ai_worker(self):
        def ai_worker():
            while self.ai_worker_running:
                try:
                    task = self.detect_queue.get(timeout=0.1)
                except queue.Empty:
                    continue

                if task is None:
                    break

                img_crop, trigger_type = task
                t0 = time.time()
                pill_count = 0
                detected_drug = None
                boxes_to_draw = []

                if self.model_loaded and self.model is not None:
                    # Chạy mô hình YOLOv8 thật
                    try:
                        results = self.model.predict(img_crop, imgsz=416, conf=CONFIG["conf_thresh"],
                                                     device="cpu", verbose=False)
                        best_drug_conf = 0.0
                        for r in results:
                            for box in r.boxes:
                                conf = float(box.conf[0])
                                cls = int(box.cls[0])
                                bx1, by1, bx2, by2 = map(int, box.xyxy[0])
                                label = self.model.names[cls]
                                if label == "pill":
                                    pill_count += 1
                                    boxes_to_draw.append(((bx1, by1, bx2, by2), f"pill: {conf:.2f}", (255, 255, 0)))
                                else:
                                    if conf > best_drug_conf:
                                        best_drug_conf = conf
                                        detected_drug = label
                                    boxes_to_draw.append(((bx1, by1, bx2, by2), f"{label}: {conf:.2f}", (255, 0, 255)))
                    except Exception as e:
                        print("Lỗi YOLO Inference:", e)
                else:
                    # Chế độ Demo thông minh (khi chưa có best.pt)
                    time.sleep(0.08)  # Mô phỏng độ trễ suy luận
                    detected_drug = CONFIG["target_drug"]
                    pill_count = CONFIG["required_pills"]
                    # Tạo các box minh họa trực quan
                    h, w = img_crop.shape[:2]
                    boxes_to_draw.append(((20, 20, w - 20, h - 20), f"{detected_drug}: 0.95", (255, 0, 255)))
                    for r in range(2):
                        for c in range(3):
                            px1 = int(w * 0.15 + c * (w * 0.28))
                            py1 = int(h * 0.35 + r * (h * 0.30))
                            boxes_to_draw.append(((px1, py1, px1 + 50, py1 + 50), "pill: 0.92", (255, 255, 0)))

                latency = (time.time() - t0) * 1000

                # Đánh giá kết quả theo tiêu chuẩn Recipe
                if detected_drug != CONFIG["target_drug"]:
                    res_status = "ERROR"
                    res_text = "SAI LOẠI / KHÔNG NHẬN DIỆN"
                    cmd = "VAT1"
                elif pill_count == CONFIG["required_pills"]:
                    res_status = "FULL"
                    res_text = f"ĐÚNG LOẠI – ĐỦ {CONFIG['required_pills']} VIÊN"
                    cmd = "VAT3"
                else:
                    res_status = "MISSING"
                    res_text = f"ĐÚNG LOẠI – THIẾU VIÊN ({pill_count}/{CONFIG['required_pills']})"
                    cmd = "VAT2"

                self.result_queue.put({
                    "status": res_status,
                    "text": res_text,
                    "drug_name": detected_drug if detected_drug else "Không nhận diện",
                    "pill_count": pill_count,
                    "cmd": cmd,
                    "latency": latency,
                    "boxes": boxes_to_draw,
                    "annotated_frame": img_crop
                })
                self.detect_queue.task_done()

        self.worker_thread = threading.Thread(target=ai_worker, daemon=True)
        self.worker_thread.start()

    # ==============================================================================
    # GIAO TIẾP SERIAL AN TOÀN
    # ==============================================================================
    def send_serial(self, cmd):
        if not self.is_simulation_serial and self.ser is not None and self.ser.is_open:
            try:
                self.ser.write((cmd + "\n").encode("utf-8"))
                self.log_event(f"Serial gửi: {cmd}")
            except Exception as e:
                self.log_event(f"Lệnh '{cmd}' (Serial Write: {e})")
        else:
            self.log_event(f"[MÔ PHỎNG SERIAL] -> Lệnh '{cmd}'")

    # ==============================================================================
    # VÒNG LẶP RENDER VIDEO & MÁY TRẠNG THÁI (STATE MACHINE)
    # ==============================================================================
    def _render_loop(self):
        if self.is_closed or self.stream is None:
            return

        frame = self.stream.read()
        if frame is None:
            if not self.is_closed:
                self.render_timer = self.root.after(20, self._render_loop)
            return

        # Tính toán FPS
        self.fps_frame_count += 1
        elapsed = time.time() - self.fps_start_time
        if elapsed >= 1.0:
            self.current_fps = self.fps_frame_count / elapsed
            self.lbl_fps.config(text=f"FPS: {self.current_fps:.1f}")
            self.fps_frame_count = 0
            self.fps_start_time = time.time()

        h, w = frame.shape[:2]
        # Crop tọa độ an toàn
        y1, y2 = min(CONFIG["crop_y1"], h), min(CONFIG["crop_y2"], h)
        x1, x2 = min(CONFIG["crop_x1"], w), min(CONFIG["crop_x2"], w)
        crop_view = frame[y1:y2, x1:x2]
        if crop_view.size == 0:
            self.root.after(20, self._render_loop)
            return

        display_frame = crop_view.copy()
        ch, cw = crop_view.shape[:2]

        # Vùng kiểm tra ROI
        rx = min(CONFIG["roi_x"], cw - 10)
        ry = min(CONFIG["roi_y"], ch - 10)
        rw = min(CONFIG["roi_w"], cw - rx)
        rh = min(CONFIG["roi_h"], ch - ry)
        roi = crop_view[ry:ry + rh, rx:rx + rw]

        # Vẽ khung ROI: Xanh khi đang chạy, Vàng khi đang phân tích
        roi_color = (0, 255, 0) if self.running_state == "RUNNING" else (0, 200, 255)
        cv2.rectangle(display_frame, (rx, ry), (rx + rw, ry + rh), roi_color, 2)
        cv2.putText(display_frame, "ROI INSPECTION ZONE", (rx + 8, max(20, ry + 22)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, roi_color, 2)

        # Phát hiện chuyển động vỉ thuốc vào ROI khi đang ở chế độ RUNNING
        object_inside_roi = False
        if self.running_state == "RUNNING" and roi.size > 0:
            fgmask = self.fgbg.apply(roi, learningRate=-1)
            fgmask = cv2.morphologyEx(fgmask, cv2.MORPH_OPEN, self.kernel)
            fgmask = cv2.dilate(fgmask, self.kernel, iterations=2)
            contours, _ = cv2.findContours(fgmask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if contours:
                biggest = max(contours, key=cv2.contourArea)
                area = cv2.contourArea(biggest)
                # Điều kiện phát hiện vật thể linh hoạt
                if area > (rw * rh * 0.15):
                    bx, by, bw, bh = cv2.boundingRect(biggest)
                    cv2.rectangle(display_frame, (rx + bx, ry + by), (rx + bx + bw, ry + by + bh), (0, 255, 255), 2)
                    # Kiểm tra vật đã đi vào sâu bên trong ROI
                    if bx > 5 and (bx + bw) < (rw - 5):
                        object_inside_roi = True

        # KÍCH HOẠT CHU TRÌNH PHÂN LOẠI
        now = time.time()
        if self.running_state == "RUNNING" and object_inside_roi and (now - self.last_detected_time > 2.0):
            self.last_detected_time = now
            self._trigger_inspection(crop_view)

        # Kiểm tra xem Worker AI có trả kết quả về không
        self._check_ai_results()

        # Hiển thị trạng thái lên video
        state_badge = f"STATUS: {self.running_state}"
        badge_bg = (0, 150, 0) if self.running_state == "RUNNING" else (0, 80, 200)
        cv2.rectangle(display_frame, (10, 10), (220, 42), badge_bg, -1)
        cv2.putText(display_frame, state_badge, (18, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

        self._show_on_gui(display_frame)
        if not self.is_closed:
            self.render_timer = self.root.after(15, self._render_loop)

    def _trigger_inspection(self, crop_frame):
        """Kích hoạt chu trình kiểm tra vỉ thuốc"""
        self.running_state = "ANALYZING"
        self.send_serial("STOP")  # Dừng băng tải
        self.lbl_state_indicator.config(text="TRẠNG THÁI: ĐANG PHÂN TÍCH AI...", bg="#CA8A04", fg="white")
        self.footer.config(text="Vỉ thuốc đã vào vị trí. Đang chạy mô hình AI nhận diện...")

        if self.detect_queue.empty():
            self.detect_queue.put((crop_frame.copy(), "AUTO"))

    def _check_ai_results(self):
        """Đọc kết quả từ hàng đợi bất đồng bộ của Worker Thread"""
        try:
            res = self.result_queue.get_nowait()
        except queue.Empty:
            return

        # Cập nhật kết quả phân loại
        status = res["status"]
        text = res["text"]
        cmd = res["cmd"]
        drug_name = res["drug_name"]
        pill_count = res["pill_count"]
        latency = res["latency"]

        self.lbl_res_name.config(text=drug_name)
        self.lbl_res_count.config(text=str(pill_count))
        self.lbl_latency.config(text=f"AI Latency: {latency:.1f}ms")

        # Gửi lệnh gạt phân loại
        self.send_serial(cmd)
        self.running_state = "SORTING"

        if status == "FULL":
            self.count_full += 1
            self.banner_result.config(text=text, bg="#15803D", fg="white")
            self.lbl_count_full.config(text=str(self.count_full))
        elif status == "MISSING":
            self.count_missing += 1
            self.banner_result.config(text=text, bg="#7E22CE", fg="white")
            self.lbl_count_missing.config(text=str(self.count_missing))
        else:
            self.count_error += 1
            self.banner_result.config(text=text, bg="#B91C1C", fg="white")
            self.lbl_count_error.config(text=str(self.count_error))

        self.total_checked = self.count_full + self.count_missing + self.count_error
        yield_rate = (self.count_full / self.total_checked * 100.0) if self.total_checked > 0 else 100.0
        self.lbl_yield.config(text=f"Tỷ lệ đạt chuẩn (Yield): {yield_rate:.1f}% ({self.count_full}/{self.total_checked})")

        self.log_event(f"Vỉ #{self.total_checked}: {text} -> Lệnh '{cmd}'")

        # CƠ CHẾ TỰ ĐỘNG CHẠY TIẾP KHÉP KÍN (AUTO-RESUME)
        if self.var_autoresume.get():
            self.lbl_state_indicator.config(text="TRẠNG THÁI: GẠT XONG - CHUẨN BỊ CHẠY TIẾP",
                                            bg="#0284C7", fg="white")
            self.footer.config(text=f"Đã gửi lệnh {cmd}. Băng tải sẽ tự động chạy tiếp sau {CONFIG['resume_delay']}s...")
            # Hủy timer cũ nếu có
            if self.auto_resume_timer:
                self.root.after_cancel(self.auto_resume_timer)
            delay_ms = int(CONFIG["resume_delay"] * 1000)
            self.auto_resume_timer = self.root.after(delay_ms, self._auto_resume_conveyor)
        else:
            self.running_state = "IDLE"
            self.is_running = False
            self.lbl_state_indicator.config(text="TRẠNG THÁI: DỪNG (BẤM START ĐỂ TIẾP TỤC)",
                                            bg="#475569", fg="white")
            self.footer.config(text=f"Đã phân loại xong. Chế độ bán tự động: Nhấn START để tiếp tục.")

    def _auto_resume_conveyor(self):
        """Tự động khởi động lại băng tải sau khi cơ cấu gạt xong"""
        if self.is_running:
            self.send_serial("START")
            self.running_state = "RUNNING"
            self.lbl_state_indicator.config(text="TRẠNG THÁI: BĂNG TẢI ĐANG CHẠY", bg="#16A34A", fg="white")
            self.footer.config(text="Băng tải đang chạy liên tục. Đang theo dõi vỉ thuốc tiếp theo...")

    # ==============================================================================
    # CÁC HÀNH ĐỘNG NÚT BẤM (OPERATIONAL ACTIONS)
    # ==============================================================================
    def action_start(self):
        self.is_running = True
        self.running_state = "RUNNING"
        self.send_serial("START")
        self.lbl_state_indicator.config(text="TRẠNG THÁI: BĂNG TẢI ĐANG CHẠY", bg="#16A34A", fg="white")
        self.footer.config(text="Đã phát lệnh START. Băng tải đang chạy.")
        self.log_event("Người vận hành nhấn START băng tải.")

    def action_stop(self):
        self.is_running = False
        self.running_state = "IDLE"
        if self.auto_resume_timer:
            self.root.after_cancel(self.auto_resume_timer)
        self.send_serial("STOP")
        self.lbl_state_indicator.config(text="TRẠNG THÁI: HỆ THỐNG ĐÃ DỪNG", bg="#DC2626", fg="white")
        self.footer.config(text="Đã dừng băng tải.")
        self.log_event("Người vận hành nhấn STOP dừng hệ thống.")

    def action_test_trigger(self):
        """Nút Test Gạt: Khách hàng có thể kiểm thử chu trình mà không cần băng tải thật"""
        if self.stream is None:
            return
        frame = self.stream.read()
        if frame is not None:
            h, w = frame.shape[:2]
            crop_view = frame[min(CONFIG["crop_y1"], h):min(CONFIG["crop_y2"], h),
                              min(CONFIG["crop_x1"], w):min(CONFIG["crop_x2"], w)]
            self._trigger_inspection(crop_view)
            self.log_event("[TEST GẠT] Kích hoạt kiểm thử chu trình phân loại mẫu.")

    def action_reset(self):
        self.count_full = 0
        self.count_missing = 0
        self.count_error = 0
        self.total_checked = 0
        self.lbl_count_full.config(text="0")
        self.lbl_count_missing.config(text="0")
        self.lbl_count_error.config(text="0")
        self.lbl_yield.config(text="Tỷ lệ đạt chuẩn (Yield): 100.0%")
        self.lbl_res_name.config(text="--")
        self.lbl_res_count.config(text="--")
        self.banner_result.config(text="CHƯA CÓ KẾT QUẢ", bg="#334155", fg="#94A3B8")
        self.log_event("Đã đặt lại bộ đếm thống kê về 0.")

    def export_csv_report(self):
        """Xuất báo cáo nhật ký ra file CSV"""
        if self.log_list.size() == 0:
            messagebox.showinfo("Thông báo", "Chưa có dữ liệu nhật ký để xuất.")
            return
        filename = f"BaoCao_KCS_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        filepath = BASE_DIR / filename
        try:
            with open(filepath, mode="w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["STT", "Thời gian & Sự kiện"])
                for idx in range(self.log_list.size()):
                    writer.writerow([idx + 1, self.log_list.get(idx)])
            messagebox.showinfo("Thành công", f"Đã xuất báo cáo KCS tại:\n{filepath.name}")
        except Exception as e:
            messagebox.showerror("Lỗi", f"Không xuất được file: {e}")

    # ==============================================================================
    # CỬA SỔ CẤU HÌNH THÔNG SỐ (RECIPE & HARDWARE SETTINGS)
    # ==============================================================================
    def open_config_modal(self):
        modal = tk.Toplevel(self.root)
        modal.title("Cấu hình Hệ thống & Recipe")
        modal.geometry("450x420")
        modal.configure(bg="#1E293B")
        modal.grab_set()

        tk.Label(modal, text="CẤU HÌNH THÔNG SỐ VẬN HÀNH", font=("Segoe UI", 12, "bold"),
                 fg="#38BDF8", bg="#1E293B").pack(pady=12)

        form = tk.Frame(modal, bg="#1E293B")
        form.pack(fill="x", padx=24)

        # 1. Tên thuốc mục tiêu
        tk.Label(form, text="Tên thuốc chuẩn (Recipe):", font=("Segoe UI", 9),
                 fg="#CBD5E1", bg="#1E293B").grid(row=0, column=0, sticky="w", pady=6)
        ent_drug = tk.Entry(form, font=("Segoe UI", 9), width=18)
        ent_drug.insert(0, CONFIG["target_drug"])
        ent_drug.grid(row=0, column=1, sticky="e", pady=6)

        # 2. Số viên yêu cầu
        tk.Label(form, text="Số viên yêu cầu:", font=("Segoe UI", 9),
                 fg="#CBD5E1", bg="#1E293B").grid(row=1, column=0, sticky="w", pady=6)
        ent_pills = tk.Entry(form, font=("Segoe UI", 9), width=18)
        ent_pills.insert(0, str(CONFIG["required_pills"]))
        ent_pills.grid(row=1, column=1, sticky="e", pady=6)

        # 3. Độ trễ gạt (giây)
        tk.Label(form, text="Độ trễ gạt tự động (giây):", font=("Segoe UI", 9),
                 fg="#CBD5E1", bg="#1E293B").grid(row=2, column=0, sticky="w", pady=6)
        ent_delay = tk.Entry(form, font=("Segoe UI", 9), width=18)
        ent_delay.insert(0, str(CONFIG["resume_delay"]))
        ent_delay.grid(row=2, column=1, sticky="e", pady=6)

        # 4. Cổng COM
        tk.Label(form, text="Cổng Serial (COM):", font=("Segoe UI", 9),
                 fg="#CBD5E1", bg="#1E293B").grid(row=3, column=0, sticky="w", pady=6)
        # Quét cổng COM khả dụng
        available_ports = ["Mô phỏng (Simulation)"]
        if SERIAL_AVAILABLE:
            for p in serial.tools.list_ports.comports():
                available_ports.append(p.device)
        cb_port = ttk.Combobox(form, values=available_ports, width=16)
        cb_port.set(CONFIG["serial_port"] if not self.is_simulation_serial else "Mô phỏng (Simulation)")
        cb_port.grid(row=3, column=1, sticky="e", pady=6)

        # 5. File mô hình .pt
        tk.Label(modal, text="Mô hình YOLO (.pt):", font=("Segoe UI", 9),
                 fg="#CBD5E1", bg="#1E293B").pack(anchor="w", padx=24, pady=(10, 2))
        lbl_model_status = tk.Label(modal, text=f"Hiện tại: {DEFAULT_MODEL_PATH if self.model_loaded else 'Chế độ Demo'}",
                                    font=("Consolas", 8), fg="#94A3B8", bg="#1E293B")
        lbl_model_status.pack(anchor="w", padx=24)

        def pick_model_file():
            p = filedialog.askopenfilename(filetypes=[("YOLO Weights", "*.pt")])
            if p:
                try:
                    self.model = YOLO(p)
                    self.model_loaded = True
                    self.is_simulation_ai = False
                    self.badge_model.config(text="● YOLO: ĐÃ NẠP", fg="#10B981")
                    lbl_model_status.config(text=f"Đã nạp: {Path(p).name}", fg="#10B981")
                    self.log_event(f"Người dùng chọn model: {Path(p).name}")
                except Exception as exc:
                    messagebox.showerror("Lỗi nạp model", str(exc))

        tk.Button(modal, text="📁 Chọn file Model .pt khác", command=pick_model_file,
                  font=("Segoe UI", 8), bg="#334155", fg="white", relief="flat").pack(anchor="w", padx=24, pady=4)

        def save_and_close():
            try:
                CONFIG["target_drug"] = ent_drug.get().strip()
                CONFIG["required_pills"] = int(ent_pills.get().strip())
                CONFIG["resume_delay"] = float(ent_delay.get().strip())
                chosen_p = cb_port.get()
                if chosen_p != "Mô phỏng (Simulation)":
                    CONFIG["serial_port"] = chosen_p
                self.lbl_res_target.config(text=f"{CONFIG['target_drug']} ({CONFIG['required_pills']} viên)")
                self.log_event(f"Đã cập nhật cấu hình: {CONFIG['target_drug']} | Chuẩn: {CONFIG['required_pills']} viên.")
                modal.destroy()
            except Exception as e:
                messagebox.showerror("Lỗi giá trị", f"Vui lòng kiểm tra lại số liệu: {e}")

        tk.Button(modal, text="Lưu Cấu Hình", command=save_and_close,
                  bg="#16A34A", fg="white", font=("Segoe UI", 9, "bold"), relief="flat",
                  pady=6, width=16).pack(pady=16)

    # ==============================================================================
    # HÀM HIỂN THỊ FRAME LÊN GIAO DIỆN TKINTER
    # ==============================================================================
    def _show_on_gui(self, cv_img):
        rgb = cv2.cvtColor(cv_img, cv2.COLOR_BGR2RGB)
        target_w = self.video_label.winfo_width()
        target_h = self.video_label.winfo_height()
        if target_w < 100 or target_h < 100:
            target_w, target_h = 760, 520

        ih, iw = rgb.shape[:2]
        scale = min(target_w / iw, target_h / ih)
        new_w = max(1, int(iw * scale))
        new_h = max(1, int(ih * scale))

        resized = cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        img_pil = Image.fromarray(resized)
        self.tk_photo = ImageTk.PhotoImage(image=img_pil)
        self.video_label.config(image=self.tk_photo, text="")

    # ==============================================================================
    # GIẢI PHÓNG TÀI NGUYÊN KHI THOÁT
    # ==============================================================================
    def on_close(self):
        self.is_closed = True
        self.is_running = False
        self.ai_worker_running = False
        if hasattr(self, 'render_timer') and self.render_timer:
            try:
                self.root.after_cancel(self.render_timer)
            except Exception:
                pass
        if self.auto_resume_timer:
            try:
                self.root.after_cancel(self.auto_resume_timer)
            except Exception:
                pass

        # Gửi lệnh STOP ngắt băng tải
        try:
            if not self.is_simulation_serial and self.ser is not None and self.ser.is_open:
                try:
                    self.ser.write(b"STOP\n")
                except Exception:
                    pass
                try:
                    self.ser.close()
                except Exception:
                    pass
        except Exception:
            pass

        # Giải phóng camera
        if self.stream is not None:
            self.stream.stop()

        # Dừng worker queue
        try:
            self.detect_queue.put(None)
        except Exception:
            pass
        cv2.destroyAllWindows()
        try:
            self.root.quit()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


# ==============================================================================
# ĐIỂM KHỞI CHẠY CHÍNH (ENTRY POINT)
# ==============================================================================
if __name__ == "__main__":
    root = tk.Tk()
    app = PhanLoaiThuocProApp(root)
    root.mainloop()
