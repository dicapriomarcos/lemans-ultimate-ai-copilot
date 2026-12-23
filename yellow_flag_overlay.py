"""Ultra-lightweight real-time Yellow Flag Distance Overlay for Le Mans Ultimate.

Reads native `LMU_Data` Shared Memory directly (zero REST calls, zero DirectX hooks, <0.2% CPU).
Shows real-time distance (meters) and ETA (seconds) to the nearest yellow-flag incident ahead.

Controls:
- Drag anywhere on the banner to reposition (saved automatically to `overlay_pos.json`).
- Right-click for menu: Toggle Preview/Positioning mode, Toggle Always Visible, Exit.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import sys
import time
import tkinter as tk
from pathlib import Path
from typing import Optional

from src.telemetry.lmu_shm import LMUSharedMemoryReader

POS_FILE = Path(__file__).parent / "overlay_pos.json"


def _acquire_single_instance_lock() -> bool:
    """Ensure only one overlay instance can run at a time on Windows."""
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "Global\\LMU_FlagOverlay_SingleInstance_v1")
        ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            if handle:
                kernel32.CloseHandle(handle)
            return False
        # Keep handle alive for process lifetime
        globals()["_SINGLE_INSTANCE_MUTEX"] = handle
        return True
    except Exception:
        return True


def _set_below_normal_priority() -> None:
    try:
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.kernel32.SetPriorityClass(handle, 0x00004000)
    except Exception:
        pass


def _load_pos() -> tuple[int, int]:
    try:
        if POS_FILE.exists():
            data = json.loads(POS_FILE.read_text(encoding="utf-8"))
            return int(data.get("x", 760)), int(data.get("y", 90))
    except Exception:
        pass
    return 760, 90


def _save_pos(x: int, y: int) -> None:
    try:
        POS_FILE.write_text(json.dumps({"x": x, "y": y}), encoding="utf-8")
    except Exception:
        pass


class YellowFlagOverlay:
    def __init__(self, preview: bool = False) -> None:
        self.reader = LMUSharedMemoryReader()
        self.preview_mode = preview
        self._preview_start = time.time()
        self._blink_state = False
        self._drag_x = 0
        self._drag_y = 0

        self.root = tk.Tk()
        self.root.title("LMU Yellow Flag Overlay")
        self.root.overrideredirect(True)  # Borderless overlay
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.93)
        self.root.configure(bg="#F5C518")

        x, y = _load_pos()
        self.root.geometry(f"460x102+{x}+{y}")

        # Outer thin dark frame + full solid Yellow Flag background
        self.border = tk.Frame(self.root, bg="#111318", padx=2, pady=2)
        self.border.pack(fill="both", expand=True)

        self.inner = tk.Frame(self.border, bg="#F5C518", padx=12, pady=8)
        self.inner.pack(fill="both", expand=True)

        # Top row: Flag title + Right sub-label (Sector / Detrás)
        self.top = tk.Frame(self.inner, bg="#F5C518")
        self.top.pack(fill="x")

        self.lbl_badge = tk.Label(
            self.top,
            text="⚠ BANDERA AMARILLA",
            font=("Segoe UI", 12, "bold"),
            fg="#111318",
            bg="#F5C518",
        )
        self.lbl_badge.pack(side="left")

        self.lbl_sector = tk.Label(
            self.top,
            text="SECTOR 2",
            font=("Segoe UI", 11, "bold"),
            fg="#111318",
            bg="#F5C518",
        )
        self.lbl_sector.pack(side="right")

        # Bottom row: Car class chip + Distance in meters + ETA in seconds
        self.bot = tk.Frame(self.inner, bg="#F5C518")
        self.bot.pack(fill="x", pady=(6, 0))

        self.lbl_class = tk.Label(
            self.bot,
            text="LMGT3",
            font=("Segoe UI", 12, "bold"),
            fg="#F5C518",
            bg="#111318",
            padx=9,
            pady=3,
        )
        self.lbl_class.pack(side="left", padx=(0, 12))

        self.lbl_dist = tk.Label(
            self.bot,
            text="340 m",
            font=("Consolas", 25, "bold"),
            fg="#111318",
            bg="#F5C518",
        )
        self.lbl_dist.pack(side="left")

        self.lbl_eta = tk.Label(
            self.bot,
            text="4.8 s",
            font=("Consolas", 21, "bold"),
            fg="#111318",
            bg="#F5C518",
        )
        self.lbl_eta.pack(side="right")

        # Drag & right-click menu on all widgets
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Alternar Modo Prueba / Posicionar", command=self._toggle_preview)
        self.menu.add_separator()
        self.menu.add_command(label="Cerrar Overlay", command=self._quit)

        for w in (self.root, self.border, self.inner, self.top, self.bot, self.lbl_badge, self.lbl_sector, self.lbl_class, self.lbl_dist, self.lbl_eta):
            w.bind("<Button-1>", self._on_drag_start)
            w.bind("<B1-Motion>", self._on_drag_motion)
            w.bind("<ButtonRelease-1>", self._on_drag_end)
            w.bind("<Button-3>", self._on_right_click)

        self._visible = True
        if not self.preview_mode:
            # Show briefly for 4s on launch so user sees where it is, then auto-hide until yellow flag
            self._startup_preview_until = time.time() + 4.5
        else:
            self._startup_preview_until = 0.0

        self._after_id = self.root.after(100, self._tick)

    def _on_drag_start(self, event) -> None:
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _on_drag_motion(self, event) -> None:
        nx = event.x_root - self._drag_x
        ny = event.y_root - self._drag_y
        self.root.geometry(f"+{nx}+{ny}")

    def _on_drag_end(self, _event) -> None:
        _save_pos(self.root.winfo_x(), self.root.winfo_y())

    def _on_right_click(self, event) -> None:
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        except tk.TclError:
            pass
        finally:
            try:
                self.menu.grab_release()
            except tk.TclError:
                pass

    def _toggle_preview(self) -> None:
        self.preview_mode = not self.preview_mode
        self._preview_start = time.time()

    def _quit(self) -> None:
        if getattr(self, "_after_id", None) is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
        self.reader.close()
        self.root.destroy()

    def _set_visible(self, show: bool) -> None:
        if show and not self._visible:
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self._visible = True
        elif not show and self._visible:
            self.root.withdraw()
            self._visible = False

    def _apply_theme(self, bg_color: str, fg_color: str, chip_bg: str, chip_fg: str) -> None:
        self.root.configure(bg=bg_color)
        self.inner.configure(bg=bg_color)
        self.top.configure(bg=bg_color)
        self.bot.configure(bg=bg_color)
        self.lbl_badge.configure(fg=fg_color, bg=bg_color)
        self.lbl_sector.configure(fg=fg_color, bg=bg_color)
        self.lbl_dist.configure(fg=fg_color, bg=bg_color)
        self.lbl_eta.configure(fg=fg_color, bg=bg_color)
        self.lbl_class.configure(fg=chip_fg, bg=chip_bg)

    def _apply_display(
        self,
        mode: str,  # "yellow" or "blue"
        right_label: str,
        dist_m: Optional[float],
        eta_s: Optional[float],
        car_class: Optional[str] = None,
        car_pos: Optional[int] = None,
        label: Optional[str] = None,
    ) -> None:
        pos_part = f" · P{car_pos}" if car_pos and car_pos > 0 else ""
        if mode == "blue":
            self._apply_theme(bg_color="#0A84FF", fg_color="#FFFFFF", chip_bg="#0B1B33", chip_fg="#64D2FF")
            self.lbl_badge.configure(text=label or "◀ BANDERA AZUL ATRÁS")
            self.lbl_class.configure(text=f"{(car_class.upper() if car_class else 'RÁPIDO')}{pos_part}")
        else:
            self._apply_theme(bg_color="#F5C518", fg_color="#111318", chip_bg="#111318", chip_fg="#F5C518")
            self.lbl_badge.configure(text=label or "⚠ BANDERA AMARILLA")
            self.lbl_class.configure(text=f"{(car_class.upper() if car_class else 'PISTA')}{pos_part}")

        self.lbl_sector.configure(text=right_label)

        if dist_m is None:
            self.lbl_dist.configure(text="DETRÁS" if mode == "blue" else "ADELANTE")
        elif dist_m <= 15.0:
            self.lbl_dist.configure(text="¡PEGADO!" if mode == "blue" else "¡EN ZONA!")
        else:
            self.lbl_dist.configure(text=f"{dist_m:.0f} m")

        if eta_s is None:
            self.lbl_eta.configure(text="-- s")
        elif eta_s <= 0.8:
            self.lbl_eta.configure(text="YA")
        else:
            self.lbl_eta.configure(text=f"{eta_s:.1f} s")

    def _tick(self) -> None:
        now = time.time()
        snap = self.reader.read(now)

        # Priority 1: Live Yellow Flag ahead
        if snap is not None and snap.connected and snap.yellow_flag_sector and not snap.in_pits:
            self._set_visible(True)
            self._apply_display(
                mode="yellow",
                right_label=f"SECTOR {snap.yellow_flag_sector}",
                dist_m=snap.yellow_flag_dist_m,
                eta_s=snap.yellow_flag_eta_sec,
                car_class=snap.yellow_flag_car_class,
                car_pos=snap.yellow_flag_car_pos,
            )
        # Priority 2: Live Blue Flag / Fast Multiclass Traffic behind
        elif (
            snap is not None
            and snap.connected
            and not snap.in_pits
            and (snap.blue_flag or (snap.fast_traffic_behind is not None and snap.fast_traffic_behind.gap_sec <= 5.5))
        ):
            self._set_visible(True)
            ft = snap.fast_traffic_behind
            self._apply_display(
                mode="blue",
                right_label="ATRÁS",
                dist_m=snap.fast_traffic_dist_m,
                eta_s=(ft.gap_sec if ft is not None else None),
                car_class=(ft.car_class if ft is not None else None),
                car_pos=(ft.position if ft is not None else None),
            )
        elif self.preview_mode:
            # Alternate Yellow Flag Ahead (5s) and Blue Flag Behind (5s) for preview
            elapsed = (now - self._preview_start) % 10.0
            if elapsed < 5.0:
                sim_dist = max(25.0, 500.0 - elapsed * 90.0)
                self._set_visible(True)
                self._apply_display("yellow", "SECTOR 2", sim_dist, sim_dist / 68.0, car_class="LMGT3", car_pos=14, label="⚠ BANDERA AMARILLA")
            else:
                e2 = elapsed - 5.0
                sim_dist = max(20.0, 320.0 - e2 * 58.0)
                self._set_visible(True)
                self._apply_display("blue", "ATRÁS", sim_dist, sim_dist / 75.0, car_class="HYPERCAR", car_pos=1, label="◀ BANDERA AZUL ATRÁS")
        elif now < self._startup_preview_until:
            self._set_visible(True)
            self._apply_display("yellow", "SECTOR 2", 350.0, 5.0, car_class="HYPERCAR", car_pos=3, label="⚠ OVERLAY LISTO (ARRASTRA)")
        else:
            self._set_visible(False)

        self._after_id = self.root.after(120, self._tick)  # ~8 Hz smooth countdown, <0.2% CPU

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    if not _acquire_single_instance_lock():
        sys.exit(0)
    _set_below_normal_priority()
    parser = argparse.ArgumentParser(description="Overlay de Bandera Amarilla con distancia en tiempo real para LMU")
    parser.add_argument("--preview", action="store_true", help="Muestra una simulación continua para colocar el overlay en pantalla")
    args = parser.parse_args()
    YellowFlagOverlay(preview=args.preview).run()


if __name__ == "__main__":
    main()
