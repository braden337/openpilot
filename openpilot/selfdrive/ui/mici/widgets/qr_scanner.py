import raylib_nb as rl
from collections.abc import Callable

from openpilot.cereal.visionipc import VisionStreamType
from openpilot.selfdrive.ui.mici.onroad.cabin_camera_dialog import CabinCameraView
from openpilot.selfdrive.ui.qr_scanner import CabinScanner, scan_blocked
from openpilot.selfdrive.ui.mici.widgets.dialog import BigDialog
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, TextAlignment, gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.widgets.nav_widget import NavWidget


def qr_scan_callback[T](parse: Callable[[str], T], on_result: Callable[[T], None], invalid_message: str) -> Callable[[], None]:
  # Create the VisionIPC subscriber on first use and reuse it across scans.
  dialog: QRScannerDialog[T] | None = None

  def open_scanner():
    nonlocal dialog
    if scan_blocked(ui_state):
      return
    if dialog is None:
      try:
        dialog = QRScannerDialog(parse, on_result, invalid_message)
      except (RuntimeError, OSError):
        gui_app.push_widget(BigDialog("", tr("camera unavailable")))
        return
    gui_app.push_widget(dialog)

  return open_scanner


class QRScannerDialog[T](NavWidget):
  def __init__(self, parse: Callable[[str], T], on_qr_detected: Callable[[T], None], invalid_message: str):
    super().__init__()
    self._parse = parse
    self._invalid_message = invalid_message
    self._on_qr_detected = on_qr_detected
    self._camera_view = CabinCameraView("camerad", VisionStreamType.VISION_STREAM_CABIN)
    self._scanner = CabinScanner(ui_state, self._camera_view)
    self.set_rect(rl.Rectangle(0, 0, gui_app.width, gui_app.height))

  def show_event(self):
    super().show_event()
    gui_app.add_nav_stack_tick(self._check_camera)
    try:
      self._scanner.start(rl.get_time())
    except (RuntimeError, OSError, BufferError):
      self._camera_error()

  def _camera_error(self):
    self._scanner.stop()
    self.dismiss(lambda: gui_app.push_widget(BigDialog("", tr("camera unavailable"))) if not scan_blocked(ui_state) else None)

  def _check_camera(self):
    self._scanner.check(rl.get_time(), gui_app.get_active_widget() is self)

  def hide_event(self):
    gui_app.remove_nav_stack_tick(self._check_camera)
    self._scanner.stop()
    super().hide_event()

  def _update_state(self):
    super()._update_state()
    now = rl.get_time()
    visible = gui_app.get_active_widget() is self
    active = self._scanner.check(now, visible)
    if not visible:
      return
    if not active:
      if self._scanner.camera_error:
        self._camera_error()
      else:
        self.dismiss()
      return
    if self.is_dismissing:
      return

    result = self._scanner.scan(self._camera_view.frame, now, self._parse)
    if result is not None:
      self.dismiss(lambda: self._on_qr_detected(result) if not scan_blocked(ui_state) else None)

  def _render(self, rect):
    if gui_app.get_active_widget() is not self or scan_blocked(ui_state) or self.is_dismissing:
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
      text = self._invalid_message if rl.get_time() < self._scanner.invalid_until else tr("hold QR code to camera")
      gui_label(label_rect, text, font_size=32, font_weight=FontWeight.MEDIUM,
                alignment=TextAlignment.CENTER,
                color=rl.Color(255, 255, 255, int(255 * 0.9)))
