import raylib_nb as rl

from openpilot.cereal.visionipc import VisionStreamType
from openpilot.selfdrive.ui.onroad.cameraview import CameraView
from openpilot.selfdrive.ui.qr_scanner import QRScanner
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import TextAlignment, gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.wifi_manager import WifiManager
from openpilot.system.ui.lib.wifi_qr import WifiCredentials, parse_wifi_qr
from openpilot.system.ui.widgets import DialogResult
from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog, alert_dialog
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.widgets.network import NavButton, NetworkUI, PanelType


def _scan_blocked() -> bool:
  return ui_state.started or ui_state.ignition


def confirm_connection(wifi_manager: WifiManager, credentials: WifiCredentials):
  ssid = credentials.ssid
  if ssid == wifi_manager.tethering_ssid:
    gui_app.push_widget(alert_dialog(tr("Cannot join this device’s own hotspot.")))
    return
  saved = wifi_manager.is_connection_saved(ssid)
  text = tr('Connect to "{}"?').format(ssid)
  if not credentials.password:
    text += "\n" + tr("Open network")
  if saved:
    text += "\n" + tr("Joining this network will replace the saved connection.")

  def connect(result: DialogResult):
    if result != DialogResult.CONFIRM or _scan_blocked():
      return
    if not saved and wifi_manager.is_connection_saved(ssid):
      confirm_connection(wifi_manager, credentials)
      return
    wifi_manager.connect_to_network(ssid, credentials.password, hidden=credentials.hidden)

  # Keep the SSID out of the dialog's HTML parser.
  dialog = ConfirmDialog("", tr("Connect"), callback=connect)
  dialog.set_text(text)
  gui_app.push_widget(dialog)


class WifiQRDialog(CameraView):
  INVALID_CODE_DURATION_S = 1.5
  MARGIN = 20

  def __init__(self, wifi_manager: WifiManager):
    super().__init__("camerad", VisionStreamType.VISION_STREAM_CABIN)
    self._wifi_manager = wifi_manager
    self._scanner = QRScanner(ui_state.params)
    self._cancel = self._child(NavButton(tr("Cancel")))
    self._cancel.set_click_callback(self.dismiss)
    self._invalid_until = 0.0

  @property
  def covers_screen(self) -> bool:
    return True

  def show_event(self):
    super().show_event()
    self._interrupted = False
    gui_app.add_nav_stack_tick(self._check_camera)
    self._invalid_until = 0.0
    try:
      if self.client.is_connected():
        self.client.recv(timeout_ms=0)  # Discard any queued frame from the previous session.
      self._scanner.start(rl.get_time())
    except (RuntimeError, OSError, BufferError):
      self._camera_error()

  def _check_camera(self):
    # Full-screen overlays can suppress rendering while the scanner is still on the stack.
    if _scan_blocked() or gui_app.get_active_widget() is not self:
      self._interrupted = True
      self.frame = None
      self._scanner.stop()
    else:
      self._scanner.active(rl.get_time(), False)

  def hide_event(self):
    gui_app.remove_nav_stack_tick(self._check_camera)
    self._scanner.stop()
    self.frame = None
    super().hide_event()

  def _camera_error(self):
    self.dismiss()
    gui_app.push_widget(alert_dialog(tr("Camera unavailable")))

  def _render(self, rect: rl.Rectangle):
    now = rl.get_time()
    active = self._scanner.active(now, _scan_blocked())
    if gui_app.get_active_widget() is not self:
      return
    if not active:
      if self.frame is None and not self._interrupted and not _scan_blocked():
        self._camera_error()
      else:
        self.dismiss()
      return

    rl.draw_rectangle_rec(rect, rl.BLACK)
    try:
      super()._render(rect)
    except (RuntimeError, OSError, BufferError):
      self._camera_error()
      return

    if now >= self._invalid_until:
      data = self._scanner.poll(self.frame, now)
      if data is not None:
        try:
          credentials = parse_wifi_qr(data)
        except ValueError:
          self._invalid_until = now + self.INVALID_CODE_DURATION_S
        else:
          self.dismiss()
          confirm_connection(self._wifi_manager, credentials)
          return

    message = tr("Starting camera…") if self.frame is None else tr("Show a Wi-Fi QR code to the cabin camera")
    if now < self._invalid_until:
      message = tr("Invalid or unsupported Wi-Fi QR code")
    bar = rl.Rectangle(rect.x, rect.y, rect.width, self._cancel.rect.height + 2 * self.MARGIN)
    rl.draw_rectangle_rec(bar, rl.BLACK)
    self._cancel.set_position(bar.x + bar.width - self._cancel.rect.width - self.MARGIN, bar.y + self.MARGIN)
    bar.width -= self._cancel.rect.width + 2 * self.MARGIN
    gui_label(bar, message, font_size=52, alignment=TextAlignment.CENTER)
    self._cancel.render()


class SettingsNetworkUI(NetworkUI):
  """Only installed settings have a manager available to start camerad."""
  def __init__(self, wifi_manager: WifiManager):
    super().__init__(wifi_manager)
    self._scan_qr = self._child(NavButton(tr("Scan QR")))
    self._scan_qr.set_click_callback(self._open_scanner)
    self._qr_dialog: WifiQRDialog | None = None

  def _open_scanner(self):
    if _scan_blocked():
      return
    # Reuse VisionIPC subscribers across scans.
    if self._qr_dialog is None:
      try:
        self._qr_dialog = WifiQRDialog(self._wifi_manager)
      except (RuntimeError, OSError):
        gui_app.push_widget(alert_dialog(tr("Camera unavailable")))
        return
    gui_app.push_widget(self._qr_dialog)

  def _render(self, rect):
    super()._render(rect)
    if self._current_panel == PanelType.WIFI and not _scan_blocked():
      self._scan_qr.set_position(rect.x + (rect.width - self._scan_qr.rect.width) / 2, self._nav_button.rect.y)
      self._scan_qr.render()
