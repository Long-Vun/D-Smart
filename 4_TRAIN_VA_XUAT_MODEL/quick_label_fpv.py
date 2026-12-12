#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
File 6: `quick_label_fpv.py` (Zoom Con Lăn Chuột + Kéo Pan Chuột Phải + Auto-Track 11 Ảnh)
==========================================================================================
Công cụ Gán Nhãn Nhanh "Click 4 Góc — Tự Sinh 8 Nhãn Chuẩn" cho Bãi Đỗ Xe FPV
Hỗ trợ:
- Lăn con lăn chuột (Mouse Wheel) hoặc phím [+] / [-]: Phóng to / thu nhỏ (Zoom 1x -> 10x) ngay tại vị trí chuột!
- Giữ chuột phải (Right-Click Drag) hoặc chuột giữa: Kéo di chuyển ảnh (Pan) khi đang phóng to.
- Phím [0]: Reset góc nhìn về mặc định (100%).
- Click chuột trái 4 góc (TL -> TR -> BR -> BL): Tự sinh 8 nhãn chuẩn YOLO (4 corner + 2 horizontal + 2 vertical).
- Nút [A] (hoặc phím A): Chỉ cần chấm Ảnh 1 -> Tự động trượt theo chuyển động camera (Optical Flow) cho cả 10 ảnh còn lại!
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np
from PIL import Image, ImageTk


def generate_yolo_labels_from_quads(
    quads: List[List[Tuple[float, float]]], img_w: int, img_h: int
) -> List[str]:
    yolo_lines: List[str] = []
    cw, ch = 0.022, 0.028

    for q in quads:
        for px, py in q:
            cx = min(max(px / img_w, 0.0), 1.0)
            cy = min(max(py / img_h, 0.0), 1.0)
            yolo_lines.append(f"0 {cx:.6f} {cy:.6f} {cw:.6f} {ch:.6f}")

        edges = [(q[0], q[1]), (q[1], q[2]), (q[2], q[3]), (q[3], q[0])]
        for p1, p2 in edges:
            dx, dy = abs(p2[0] - p1[0]), abs(p2[1] - p1[1])
            cls_id = 1 if dx >= dy else 2
            cx = min(max(((p1[0] + p2[0]) * 0.5) / img_w, 0.0), 1.0)
            cy = min(max(((p1[1] + p2[1]) * 0.5) / img_h, 0.0), 1.0)
            bw = min(max(dx / img_w, 0.016), 1.0)
            bh = min(max(dy / img_h, 0.016), 1.0)
            yolo_lines.append(f"{cls_id} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")

    return yolo_lines


def track_quads_optical_flow(
    prev_gray: np.ndarray,
    next_gray: np.ndarray,
    quads: List[List[Tuple[float, float]]],
) -> List[List[Tuple[float, float]]]:
    if not quads:
        return []
    pts = np.array([pt for q in quads for pt in q], dtype=np.float32).reshape(-1, 1, 2)
    next_pts, status, _ = cv2.calcOpticalFlowPyrLK(
        prev_gray,
        next_gray,
        pts,
        None,
        winSize=(31, 31),
        maxLevel=4,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01),
    )
    if next_pts is None or status is None or np.sum(status) < 4:
        return quads

    good_old = pts[status.flatten() == 1].reshape(-1, 2)
    good_new = next_pts[status.flatten() == 1].reshape(-1, 2)
    H, _ = (
        cv2.findHomography(good_old, good_new, cv2.RANSAC, 5.0)
        if len(good_old) >= 4
        else (None, None)
    )

    new_quads: List[List[Tuple[float, float]]] = []
    idx = 0
    for q in quads:
        nq: List[Tuple[float, float]] = []
        for pt in q:
            if status[idx][0] == 1:
                nx, ny = float(next_pts[idx][0][0]), float(next_pts[idx][0][1])
            elif H is not None:
                vec = np.array([[[pt[0], pt[1]]]], dtype=np.float32)
                trans = cv2.perspectiveTransform(vec, H)
                nx, ny = float(trans[0][0][0]), float(trans[0][0][1])
            else:
                nx, ny = pt
            nq.append((nx, ny))
            idx += 1
        new_quads.append(nq)
    return new_quads


class FPVQuickLabelerApp:
    def __init__(self, dataset_dir: str = "datasets/fpv_parking") -> None:
        self.root_dir = Path(dataset_dir)
        self.img_root = self.root_dir / "images"
        self.lbl_root = self.root_dir / "labels"
        self.images = sorted(
            list(self.img_root.rglob("*.jpg")) + list(self.img_root.rglob("*.png")),
            key=lambda p: p.name,
        )
        if not self.images:
            raise FileNotFoundError(
                f"Không tìm thấy ảnh trong {self.img_root.resolve()}"
            )

        self.idx = 0
        self.pil_orig: Image.Image | None = None
        self.orig_w = 1
        self.orig_h = 1

        # Kích thước khung nhìn cố định trên màn hình
        self.view_w = 1280
        self.view_h = 720
        self.base_scale = 1.0
        self.zoom = 1.0  # 1.0x -> 10.0x
        self.offset_x = 0.0  # Tọa độ góc trên-trái trên ảnh gốc đang hiển thị
        self.offset_y = 0.0

        self.pan_start_x = 0
        self.pan_start_y = 0
        self.current_pts: List[Tuple[float, float]] = []
        self.all_quads: List[List[Tuple[float, float]]] = []
        self.last_saved_quads: List[List[Tuple[float, float]]] = []
        self.tk_img = None

        self.win = tk.Tk()
        self.win.title(
            "FPV Parking Labeler (Lăn chuột: ZOOM | Giữ chuột phải: KÉO PAN | Chuột trái: CHẤM GÓC)"
        )
        self.win.configure(bg="#1e1e1e")

        toolbar = tk.Frame(self.win, bg="#2d2d2d", padx=8, pady=6)
        toolbar.pack(fill=tk.X)
        self.lbl_status = tk.Label(
            toolbar,
            text="",
            fg="#00ff99",
            bg="#2d2d2d",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_status.pack(side=tk.LEFT, padx=4)

        btn_cfg = {"font": ("Segoe UI", 9, "bold"), "padx": 6, "pady": 3}
        tk.Button(
            toolbar,
            text="[A] Chấm 1 ảnh -> Tự gán 11 ảnh",
            bg="#ff5722",
            fg="white",
            command=self.auto_propagate_all,
            **btn_cfg,
        ).pack(side=tk.RIGHT, padx=3)
        tk.Button(
            toolbar,
            text="[S] Lưu & Tiếp",
            bg="#28a745",
            fg="white",
            command=self.save_and_next,
            **btn_cfg,
        ).pack(side=tk.RIGHT, padx=3)
        tk.Button(
            toolbar,
            text="[0] Reset Zoom",
            bg="#007bff",
            fg="white",
            command=self.reset_zoom,
            **btn_cfg,
        ).pack(side=tk.RIGHT, padx=3)
        tk.Button(
            toolbar,
            text="[+] Zoom In",
            bg="#17a2b8",
            fg="white",
            command=lambda: self.zoom_at(self.view_w // 2, self.view_h // 2, 1.35),
            **btn_cfg,
        ).pack(side=tk.RIGHT, padx=3)
        tk.Button(
            toolbar,
            text="[-] Zoom Out",
            bg="#17a2b8",
            fg="white",
            command=lambda: self.zoom_at(self.view_w // 2, self.view_h // 2, 1 / 1.35),
            **btn_cfg,
        ).pack(side=tk.RIGHT, padx=3)
        tk.Button(
            toolbar,
            text="[Z] Hoàn tác",
            bg="#6c757d",
            fg="white",
            command=self.undo_last,
            **btn_cfg,
        ).pack(side=tk.RIGHT, padx=3)
        tk.Button(
            toolbar,
            text="[C] Xóa hết",
            bg="#ffc107",
            fg="black",
            command=self.clear_all,
            **btn_cfg,
        ).pack(side=tk.RIGHT, padx=3)
        tk.Button(
            toolbar,
            text="[Q] Thoát",
            bg="#dc3545",
            fg="white",
            command=self.quit_app,
            **btn_cfg,
        ).pack(side=tk.RIGHT, padx=3)

        self.canvas = tk.Canvas(
            self.win,
            width=self.view_w,
            height=self.view_h,
            bg="#111111",
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        # Sự kiện chuột: Chuột trái chấm điểm, Con lăn Zoom, Chuột phải/giữa Kéo Pan
        self.canvas.bind("<Button-1>", self.on_left_click)
        self.canvas.bind("<MouseWheel>", self.on_mouse_wheel)  # Windows
        self.canvas.bind("<ButtonPress-3>", self.on_pan_start)
        self.canvas.bind("<B3-Motion>", self.on_pan_move)
        self.canvas.bind("<ButtonPress-2>", self.on_pan_start)
        self.canvas.bind("<B2-Motion>", self.on_pan_move)

        for k, fn in [
            ("a", self.auto_propagate_all),
            ("A", self.auto_propagate_all),
            ("s", self.save_and_next),
            ("S", self.save_and_next),
            ("0", self.reset_zoom),
            ("plus", lambda: self.zoom_at(self.view_w // 2, self.view_h // 2, 1.35)),
            ("equal", lambda: self.zoom_at(self.view_w // 2, self.view_h // 2, 1.35)),
            ("minus", lambda: self.zoom_at(self.view_w // 2, self.view_h // 2, 1 / 1.35)),
            ("z", self.undo_last),
            ("Z", self.undo_last),
            ("c", self.clear_all),
            ("C", self.clear_all),
            ("q", self.quit_app),
            ("Q", self.quit_app),
            ("Escape", self.quit_app),
        ]:
            self.win.bind(f"<{k}>", lambda e, f=fn: f())

        self.load_current_image()

    @property
    def eff_scale(self) -> float:
        return self.base_scale * self.zoom

    def img_to_screen(self, ix: float, iy: float) -> Tuple[float, float]:
        s = self.eff_scale
        return ((ix - self.offset_x) * s, (iy - self.offset_y) * s)

    def screen_to_img(self, sx: float, sy: float) -> Tuple[float, float]:
        s = self.eff_scale
        return (self.offset_x + sx / s, self.offset_y + sy / s)

    def clamp_offsets(self) -> None:
        s = self.eff_scale
        vis_w = self.view_w / s
        vis_h = self.view_h / s
        max_ox = max(0.0, self.orig_w - vis_w)
        max_oy = max(0.0, self.orig_h - vis_h)
        self.offset_x = min(max(0.0, self.offset_x), max_ox)
        self.offset_y = min(max(0.0, self.offset_y), max_oy)

    def zoom_at(self, sx: float, sy: float, factor: float) -> None:
        # Giữ nguyên điểm ảnh dưới con trỏ chuột khi phóng to / thu nhỏ
        ix, iy = self.screen_to_img(sx, sy)
        new_zoom = min(max(self.zoom * factor, 1.0), 10.0)
        self.zoom = new_zoom
        s = self.eff_scale
        self.offset_x = ix - sx / s
        self.offset_y = iy - sy / s
        self.clamp_offsets()
        self.redraw()

    def reset_zoom(self) -> None:
        self.zoom = 1.0
        self.offset_x = 0.0
        self.offset_y = 0.0
        self.redraw()

    def on_mouse_wheel(self, event) -> None:
        factor = 1.25 if event.delta > 0 else (1.0 / 1.25)
        self.zoom_at(event.x, event.y, factor)

    def on_pan_start(self, event) -> None:
        self.pan_start_x = event.x
        self.pan_start_y = event.y

    def on_pan_move(self, event) -> None:
        dx = event.x - self.pan_start_x
        dy = event.y - self.pan_start_y
        self.pan_start_x = event.x
        self.pan_start_y = event.y
        s = self.eff_scale
        self.offset_x -= dx / s
        self.offset_y -= dy / s
        self.clamp_offsets()
        self.redraw()

    def load_current_image(self) -> None:
        if self.idx >= len(self.images):
            print("\n[HOÀN TẤT] Đã gán nhãn xong toàn bộ ảnh!")
            self.win.destroy()
            return
        self.pil_orig = Image.open(self.images[self.idx]).convert("RGB")
        self.orig_w, self.orig_h = self.pil_orig.size
        self.base_scale = min(1280.0 / self.orig_w, 720.0 / self.orig_h)
        self.view_w = int(self.orig_w * self.base_scale)
        self.view_h = int(self.orig_h * self.base_scale)
        self.canvas.config(width=self.view_w, height=self.view_h)
        self.zoom = 1.0
        self.offset_x = 0.0
        self.offset_y = 0.0
        self.current_pts.clear()
        self.all_quads.clear()
        self.redraw()

    def redraw(self) -> None:
        if self.pil_orig is None:
            return
        self.canvas.delete("all")

        # Cắt đúng vùng ảnh đang nhìn thấy (Viewport Crop) để zoom siêu nét & mượt
        s = self.eff_scale
        crop_w = min(self.orig_w - self.offset_x, self.view_w / s)
        crop_h = min(self.orig_h - self.offset_y, self.view_h / s)
        box = (
            int(self.offset_x),
            int(self.offset_y),
            int(min(self.orig_w, self.offset_x + crop_w)),
            int(min(self.orig_h, self.offset_y + crop_h)),
        )
        cropped = self.pil_orig.crop(box)
        disp_img = cropped.resize((self.view_w, self.view_h), Image.Resampling.BILINEAR)
        self.tk_img = ImageTk.PhotoImage(disp_img)
        self.canvas.create_image(0, 0, anchor=tk.NW, image=self.tk_img)

        img_name = self.images[self.idx].name
        self.lbl_status.config(
            text=(
                f"Ảnh [{self.idx+1}/{len(self.images)}] {img_name} | "
                f"Zoom: {self.zoom:.1f}x (Lăn chuột để Zoom, Chuột phải kéo ảnh) | "
                f"Đã chấm: {len(self.all_quads)} ô | Điểm lẻ: {len(self.current_pts)}/4"
            )
        )

        for q_idx, q in enumerate(self.all_quads, start=1):
            pts_d = [self.img_to_screen(px, py) for px, py in q]
            for i in range(4):
                p1, p2 = pts_d[i], pts_d[(i + 1) % 4]
                color = (
                    "#ff9900"
                    if abs(p2[0] - p1[0]) >= abs(p2[1] - p1[1])
                    else "#00ccff"
                )
                self.canvas.create_line(
                    p1[0], p1[1], p2[0], p2[1], fill=color, width=3
                )
                self.canvas.create_oval(
                    p1[0] - 5,
                    p1[1] - 5,
                    p1[0] + 5,
                    p1[1] + 5,
                    fill="#00ff00",
                    outline="black",
                )
            cx = sum(p[0] for p in pts_d) / 4.0
            cy = sum(p[1] for p in pts_d) / 4.0
            self.canvas.create_text(
                cx,
                cy,
                text=f"Slot #{q_idx}",
                fill="#00ff00",
                font=("Segoe UI", 11, "bold"),
            )

        for px, py in self.current_pts:
            dx, dy = self.img_to_screen(px, py)
            self.canvas.create_oval(
                dx - 6, dy - 6, dx + 6, dy + 6, fill="#ff2222", outline="white", width=2
            )

    def on_left_click(self, event) -> None:
        ix, iy = self.screen_to_img(event.x, event.y)
        ix = min(max(ix, 0.0), float(self.orig_w))
        iy = min(max(iy, 0.0), float(self.orig_h))
        self.current_pts.append((ix, iy))
        if len(self.current_pts) == 4:
            self.all_quads.append(list(self.current_pts))
            self.current_pts.clear()
        self.redraw()

    def _save_labels_for_index(self, index: int, quads, w: int, h: int) -> None:
        img_path = self.images[index]
        lbl_path = (self.lbl_root / img_path.relative_to(self.img_root)).with_suffix(
            ".txt"
        )
        lbl_path.parent.mkdir(parents=True, exist_ok=True)
        lines = generate_yolo_labels_from_quads(quads, w, h)
        lbl_path.write_text(
            "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8"
        )
        print(
            f"[ĐÃ LƯU] ({index+1}/{len(self.images)}) {img_path.name}: {len(quads)} ô đỗ -> {len(lines)} nhãn"
        )

    def auto_propagate_all(self) -> None:
        if not self.all_quads:
            print(
                "[CHÚ Ý] Bạn hãy chấm ít nhất 1 ô đỗ xe trên ảnh hiện tại rồi mới bấm [A]!"
            )
            return
        self._save_labels_for_index(self.idx, self.all_quads, self.orig_w, self.orig_h)
        prev_gray = cv2.cvtColor(
            cv2.imread(str(self.images[self.idx])), cv2.COLOR_BGR2GRAY
        )
        curr_quads = [list(q) for q in self.all_quads]

        for next_idx in range(self.idx + 1, len(self.images)):
            bgr = cv2.imread(str(self.images[next_idx]))
            if bgr is None:
                continue
            h, w = bgr.shape[:2]
            next_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            curr_quads = track_quads_optical_flow(prev_gray, next_gray, curr_quads)
            self._save_labels_for_index(next_idx, curr_quads, w, h)
            prev_gray = next_gray

        print(
            "\n[HOÀN TẤT TỰ ĐỘNG] Đã tự động trượt tọa độ và lưu nhãn cho toàn bộ 11 ảnh!"
        )
        self.win.destroy()

    def undo_last(self) -> None:
        if self.current_pts:
            self.current_pts.pop()
        elif self.all_quads:
            self.all_quads.pop()
        self.redraw()

    def clear_all(self) -> None:
        self.current_pts.clear()
        self.all_quads.clear()
        self.redraw()

    def save_and_next(self) -> None:
        self._save_labels_for_index(self.idx, self.all_quads, self.orig_w, self.orig_h)
        self.idx += 1
        self.load_current_image()

    def quit_app(self) -> None:
        self.win.destroy()


if __name__ == "__main__":
    FPVQuickLabelerApp().win.mainloop()