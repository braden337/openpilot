import time

import numpy as np
import raylib_nb as rl

from openpilot.selfdrive.ui.qr_scanner import QRScanner
from openpilot.system.ui.lib.application import TextAlignment, gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.wifi_manager import WifiManager
from openpilot.system.ui.lib.wifi_qr import WifiCredentials, parse_wifi_qr
from openpilot.system.ui.setup_camera import SetupCamera
from openpilot.system.ui.widgets import DialogResult, Widget
from openpilot.system.ui.widgets.button import Button
from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog, alert_dialog
from openpilot.system.ui.widgets.label import gui_label


def show_error(message: str):
  if gui_app.big_ui():
    gui_app.push_widget(alert_dialog(message))
  else:
    from openpilot.selfdrive.ui.mici.widgets.dialog import BigDialog
    gui_app.push_widget(BigDialog("", message))


def confirm(manager: WifiManager, credentials: WifiCredentials):
  ssid = credentials.ssid
  if ssid == manager.tethering_ssid:
    show_error(tr("Cannot join this device’s own hotspot."))
    return
  saved = manager.is_connection_saved(ssid)

  def connect():
    if not saved and manager.is_connection_saved(ssid):
      confirm(manager, credentials)
      return
    manager.connect_to_network(ssid, credentials.password, hidden=credentials.hidden)

  if gui_app.big_ui():
    text = tr('Connect to "{}"?').format(ssid)
    if not credentials.password:
      text += "\n" + tr("Open network")
    if saved:
      text += "\n" + tr("Joining this network will replace the saved connection.")
    dialog = ConfirmDialog("", tr("Connect"), callback=lambda result: connect() if result == DialogResult.CONFIRM else None)
    dialog.set_text(text)
    gui_app.push_widget(dialog)
  else:
    from openpilot.selfdrive.ui.mici.widgets.button import BigButton, GreyBigButton
    from openpilot.system.ui.widgets.scroller import NavScroller

    class Confirmation(NavScroller):
      def __init__(self):
        super().__init__()
        network = GreyBigButton(ssid, tr("secured network") if credentials.password else tr("open network"), scroll=True)
        button = BigButton(tr("connect"), tr("replaces saved login") if saved else "")
        button.set_click_callback(lambda: self.dismiss(connect))
        self._scroller.add_widgets([network, button])

    gui_app.push_widget(Confirmation())


class SetupWifiScanner(Widget):
  def __init__(self, manager: WifiManager):
    super().__init__()
    self.manager = manager
    self.camera = SetupCamera()
    self.decoder = QRScanner(None)
    self.cancel = self._child(Button(tr("Cancel"), self.dismiss, font_size=48 if gui_app.big_ui() else 28,
                                     text_padding=20 if gui_app.big_ui() else 8))
    self.frame = None
    self.invalid_until = 0.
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
    if gui_app.get_active_widget() is not self or not self.decoder.active(time.monotonic(), False):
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
        show_error(tr("Camera unavailable. Select a network to enter its password."))
      return
    now = time.monotonic()
    try:
      frame = self.camera.read()
      if frame is not None:
        self.frame = frame
        self.last_frame = now
      elif now - self.last_frame > (8 if self.frame is None else 3):
        raise RuntimeError("Camera stalled")
      payload = self.decoder.poll(frame, now) if now >= self.invalid_until else None
      self.draw_preview(rect, frame is not None, now)
    except (RuntimeError, OSError, BufferError, TypeError, ValueError):
      self.failed = True
      self.close()
      return

    if payload is not None:
      try:
        credentials = parse_wifi_qr(payload)
      except ValueError:
        self.invalid_until = now + 1.5
      else:
        self.dismiss()
        confirm(self.manager, credentials)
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
    if now < self.invalid_until:
      message = tr("Invalid Wi-Fi QR code")
    gui_label(rl.Rectangle(0, 0, rect.width - (420 if big else 136), bar), message,
              font_size=50 if big else 28, alignment=TextAlignment.CENTER)


# Same gamma lookup as the installed camera view, without importing driving UI state.
DISPLAY_CURVE = (np.clip((np.arange(1280) - 512) / 255, 0, 1) ** (1 / 1.28) * 255).round().astype(np.uint8)
