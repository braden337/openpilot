import raylib_nb as rl
from collections.abc import Callable

from openpilot.cereal.visionipc import VisionStreamType
from openpilot.selfdrive.ui.mici.onroad.cabin_camera_dialog import CabinCameraView
from openpilot.selfdrive.ui.qr_scanner import QRScanner
from openpilot.system.ui.widgets.nav_widget import NavWidget
from openpilot.selfdrive.ui.mici.widgets.dialog import BigDialog
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, TextAlignment, gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets.label import gui_label


def scan_blocked() -> bool:
  return ui_state.started or ui_state.ignition


class QRScannerDialog[T](NavWidget):
  INVALID_CODE_DURATION_S = 1.0

  def __init__(self, parse: Callable[[str], T], on_qr_detected: Callable[[T], None], invalid_message: str):
    super().__init__()
    self._parse = parse
    self._invalid_message = invalid_message
    self._on_qr_detected = on_qr_detected
    self._camera_view = CabinCameraView("camerad", VisionStreamType.VISION_STREAM_CABIN)
    self._scanner = QRScanner(ui_state.params)
    self._invalid_code_until = 0.0
    self.set_rect(rl.Rectangle(0, 0, gui_app.width, gui_app.height))

  def show_event(self):
    super().show_event()
    self._interrupted = False
    gui_app.add_nav_stack_tick(self._check_camera)
    self._invalid_code_until = 0.0
    if not scan_blocked():
      try:
        client = self._camera_view.client
        if client.is_connected():
          client.recv(timeout_ms=0)  # Discard any frame queued during the previous scan.
        self._scanner.start(rl.get_time())
      except (RuntimeError, OSError, BufferError):
        self._camera_error()

  def _camera_error(self):
    self._scanner.stop()
    self.dismiss(lambda: gui_app.push_widget(BigDialog("", tr("camera unavailable"))) if not scan_blocked() else None)

  def _check_camera(self):
    # Full-screen overlays can suppress rendering while the scanner is still on the stack.
    if scan_blocked() or gui_app.get_active_widget() is not self:
      self._interrupted = True
      self._camera_view.frame = None
      self._scanner.stop()
    else:
      self._scanner.active(rl.get_time(), False)

  def hide_event(self):
    gui_app.remove_nav_stack_tick(self._check_camera)
    self._scanner.stop()
    self._camera_view.frame = None
    super().hide_event()

  def _update_state(self):
    super()._update_state()
    now = rl.get_time()
    active = self._scanner.active(now, scan_blocked())
    if gui_app.get_active_widget() is not self:
      return
    if not active:
      if self._camera_view.frame is None and not self._interrupted and not scan_blocked():
        self._camera_error()
      else:
        self.dismiss()
      return
    if self.is_dismissing or now < self._invalid_code_until:
      return

    data = self._scanner.poll(self._camera_view.frame, now)
    if data is not None:
      try:
        result = self._parse(data)
      except ValueError:
        self._invalid_code_until = now + self.INVALID_CODE_DURATION_S
      else:
        self._scanner.stop()
        self.dismiss(lambda: self._on_qr_detected(result) if not scan_blocked() else None)

  def _render(self, rect):
    if gui_app.get_active_widget() is not self or scan_blocked():
      return
    rl.begin_scissor_mode(int(rect.x), int(rect.y), int(rect.width), int(rect.height))
    try:
      self._camera_view.render(rect)
    except (RuntimeError, OSError, BufferError):
      self._camera_error()
      return
    finally:
      rl.end_scissor_mode()

    if not self._camera_view.frame:
      gui_label(rect, tr("camera starting"), font_size=54, font_weight=FontWeight.BOLD,
                alignment=TextAlignment.CENTER)
    else:
      label_rect = rl.Rectangle(rect.x, rect.y + rect.height * 7 / 8 - 20, rect.width, 40)
      text = self._invalid_message if rl.get_time() < self._invalid_code_until else tr("hold QR code to camera")
      gui_label(label_rect, text, font_size=32, font_weight=FontWeight.MEDIUM,
                alignment=TextAlignment.CENTER,
                color=rl.Color(255, 255, 255, int(255 * 0.9)))
