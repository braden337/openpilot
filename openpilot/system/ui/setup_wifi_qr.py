import time

import numpy as np
import raylib_nb as rl

from openpilot.system.ui.lib.application import TextAlignment, gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.qr_scanner import QRScanner
from openpilot.system.ui.lib.wifi_manager import WifiManager
from openpilot.system.ui.lib.wifi_qr import parse_wifi_qr
from openpilot.system.ui.setup_camera import SetupCamera
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.button import Button
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.widgets.wifi_qr import confirm_wifi_qr, show_wifi_error


class SetupWifiScanner(Widget):
  def __init__(self, manager: WifiManager):
    super().__init__()
    self.manager = manager
    self.camera = SetupCamera()
    self.decoder = QRScanner()
    self.cancel = self._child(Button(tr("Cancel"), self.dismiss, font_size=48 if gui_app.big_ui() else 28,
                                     text_padding=20 if gui_app.big_ui() else 8))
    self.frame = None
    self.failed = False
    self.closed = False

  @property
  def covers_screen(self):
    return True

  def show_event(self):
    super().show_event()
    gui_app.add_nav_stack_tick(self.tick)
    self.last_frame = time.monotonic()
    try:
      self.camera.start()
      self.decoder.start(self.last_frame)
    except (ImportError, RuntimeError, OSError):
      self.failed = True
      self.close()

  def tick(self):
    if gui_app.get_active_widget() is not self or not self.decoder.active(time.monotonic()):
      self.close()

  def close(self):
    if self.closed:
      return
    self.closed = True
    self.frame = None
    self.decoder.stop()
    self.camera.close()

  def hide_event(self):
    gui_app.remove_nav_stack_tick(self.tick)
    self.close()
    super().hide_event()

  def _render(self, rect):
    if gui_app.get_active_widget() is not self:
      return
    if self.closed:
      self.dismiss()
      if self.failed:
        show_wifi_error(tr("Camera unavailable. Select a network to enter its password."))
      return
    now = time.monotonic()
    try:
      frame = self.camera.read()
      if frame is not None:
        self.frame = frame
        self.last_frame = now
      elif now - self.last_frame > (8 if self.frame is None else 3):
        raise RuntimeError("Camera stalled")
      credentials = self.decoder.scan(frame, now, parse_wifi_qr)
      self.draw_preview(rect, frame is not None, now)
    except (ImportError, RuntimeError, OSError, BufferError, TypeError, ValueError):
      self.failed = True
      self.close()
      return

    if credentials is not None:
      self.dismiss()
      confirm_wifi_qr(self.manager, credentials)
      return
    big = gui_app.big_ui()
    width, height, margin = (390, 110, 15) if big else (124, 50, 6)
    self.cancel.render(rl.Rectangle(rect.width - width - margin, margin, width, height))

  def draw_preview(self, rect, fresh: bool, now: float):
    big = gui_app.big_ui()
    bar = 140 if big else 62
    message = tr("Starting camera…")
    f = self.frame
    if f is not None:
      scale = min(rect.width / f.width, (rect.height - bar) / f.height)
      w, h = f.width * scale, f.height * scale
      dst = rl.Rectangle((rect.width - w) / 2, bar + (rect.height - bar - h) / 2, w, h)
      rl.cpu.target_raylib()
      rl.cpu.nv12(f.data, f.uv_offset, f.stride, f.width, f.height, dst, True, DISPLAY_CURVE, 256, fresh)
      message = tr("Show a Wi-Fi QR code to the cabin camera") if big else tr("Show Wi-Fi QR code")
    if now < self.decoder.invalid_until:
      message = tr("Invalid Wi-Fi QR code")
    gui_label(rl.Rectangle(0, 0, rect.width - (420 if big else 136), bar), message,
              font_size=50 if big else 28, alignment=TextAlignment.CENTER)


# Same gamma lookup as the installed camera view, without importing driving UI state.
DISPLAY_CURVE = (np.clip((np.arange(1280) - 512) / 255, 0, 1) ** (1 / 1.28) * 255).round().astype(np.uint8)
