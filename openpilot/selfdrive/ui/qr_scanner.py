import atexit
from contextlib import ExitStack
from typing import TYPE_CHECKING

from openpilot.system.ui.lib.qr_scanner import QRScanner

if TYPE_CHECKING:
  from openpilot.selfdrive.ui.onroad.cameraview import CameraView
  from openpilot.selfdrive.ui.ui_state import UIState


def scan_blocked(state: "UIState") -> bool:
  # Driver preview itself can delay the transition to started.
  return state.started or state.ignition


class CabinScanner(QRScanner):
  """Own only the camera requests made by this installed Wi-Fi or eSIM scan."""

  def __init__(self, state: "UIState", view: "CameraView"):
    super().__init__()
    self._state = state
    self._view = view
    self._cleanup = ExitStack()
    self.camera_error = False

  def start(self, now: float):
    self.stop()
    self.camera_error = False
    if scan_blocked(self._state):
      return

    client = self._view.client
    if client is None:
      raise RuntimeError("Camera closed")
    if client.is_connected():
      client.recv(timeout_ms=0)  # Discard a queued frame from the previous scan.

    params = self._state.params
    with ExitStack() as cleanup:
      for key in ("DisableDriverCameraIR", "IsDriverViewEnabled"):
        if not params.get_bool(key):
          cleanup.callback(params.put_bool, key, False, block=True)
          params.put_bool(key, True, block=True)
      super().start(now)
      atexit.register(self.stop)
      cleanup.callback(atexit.unregister, self.stop)
      self._cleanup = cleanup.pop_all()

  def check(self, now: float, visible: bool) -> bool:
    # Navigation ticks continue even when an overlay suppresses rendering.
    if not visible or scan_blocked(self._state):
      self.camera_error = False
      self.stop()
      return False
    if self._deadline and now >= self._deadline:
      self.camera_error = self._view.frame is None
    return self.active(now)

  def stop(self):
    super().stop()
    self._view.frame = None
    self._cleanup.close()
