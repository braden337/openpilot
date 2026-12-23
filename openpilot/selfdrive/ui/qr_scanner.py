from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from typing import TYPE_CHECKING

import numpy as np

from openpilot.common import qrcode

if TYPE_CHECKING:
  from msgq.visionipc import VisionBuf
  from openpilot.common.params import Params


# Serialize decodes even when a dialog is reopened before the previous decode finishes.
_decoder = ThreadPoolExecutor(max_workers=1)


class QRScanner:
  SCAN_INTERVAL_S = 0.25
  TIMEOUT_S = 30.0

  def __init__(self, params: "Params | None"):
    self._params = params
    self._cleanup = ExitStack()
    self._pending: Future[str | None] | None = None
    self._deadline = 0.0
    self._next_scan = 0.0

  def start(self, now: float):
    self.stop()
    if self._params is not None:  # Standalone setup owns its camera process.
      with ExitStack() as cleanup:
        for key in ("DisableDriverCameraIR", "IsDriverViewEnabled"):
          if not self._params.get_bool(key):
            cleanup.callback(self._params.put_bool, key, False, block=True)
            self._params.put_bool(key, True, block=True)
        self._cleanup = cleanup.pop_all()
    self._deadline = now + self.TIMEOUT_S
    self._next_scan = now

  def stop(self):
    self._deadline = 0.0
    if self._pending is not None:
      self._pending.cancel()
      self._pending = None
    self._cleanup.close()

  def active(self, now: float, started: bool) -> bool:
    if started or now >= self._deadline:
      self.stop()
      return False
    return True

  def poll(self, frame: "VisionBuf | None", now: float) -> str | None:
    """Collect a result on the UI thread or schedule one decode of the NV12 luma plane."""
    if now >= self._deadline:
      return None
    if self._pending is not None:
      if not self._pending.done():
        return None
      task, self._pending = self._pending, None
      try:
        return task.result()
      except Exception:
        # A bad frame must not crash the UI or expose the payload in a traceback.
        return None

    if frame is None or now < self._next_scan:
      return None
    self._next_scan = now + self.SCAN_INTERVAL_S
    if not 0 < frame.width <= frame.stride or frame.height <= 0:
      return None
    try:
      y = np.frombuffer(frame.data, dtype=np.uint8, count=frame.height * frame.stride)
      # VisionIPC can recycle the buffer while the worker is decoding.
      gray = y.reshape(frame.height, frame.stride)[:, :frame.width].copy()
    except (BufferError, TypeError, ValueError):
      return None
    self._pending = _decoder.submit(qrcode.decode, gray)
    return None
