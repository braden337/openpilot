"""AGNOS setup only. No Params, manager, hardware state daemon or external Python."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

SHM_ROOT = Path("/dev/shm")
CABIN = 1  # VisionStreamType.VISION_STREAM_CABIN


def camera_path() -> Path:
  # AGNOS invokes /usr/comma/setup through a symlink into the standalone distribution.
  return Path(sys.argv[0]).resolve().with_name("setup_camera")


def camera_available() -> bool:
  path = camera_path()
  return path.is_file() and os.access(path, os.X_OK)


def reap_child(child: subprocess.Popen):
  try:
    child.wait(timeout=2)
  except subprocess.TimeoutExpired:
    child.kill()
    child.wait(timeout=2)


class SetupCamera:
  # A new dialog can open while the last helper is releasing the camera.
  _reaper = ThreadPoolExecutor(max_workers=1)
  _closing: Future[None] | None = None

  def __init__(self):
    self._cleanup = ExitStack()
    self._restore = ExitStack()
    self._client = None
    self._process: subprocess.Popen | None = None
    self._retry = 0.
    self._waiting = False

  def start(self):
    if self._process is not None:
      raise RuntimeError("Camera already started")
    if SetupCamera._closing is not None:
      if not SetupCamera._closing.done():
        self._waiting = True
        return
      try:
        SetupCamera._closing.result()
      except subprocess.TimeoutExpired as e:
        raise RuntimeError("Previous camera did not stop") from e
      SetupCamera._closing = None
    self._waiting = False
    self._retry = 0.
    if not camera_available() or "OPENPILOT_PREFIX" in os.environ:
      raise RuntimeError("Setup camera unavailable")
    with ExitStack() as cleanup, ExitStack() as restore:
      # The client and server must use the same isolated socket and msgq paths.
      tmp = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix="setupqr_", dir="/tmp")))
      prefix = tmp.name
      shm = SHM_ROOT / ("msgq_" + prefix)
      shm.mkdir(mode=0o700)
      cleanup.callback(shutil.rmtree, shm)
      cleanup.callback(Path(f"/tmp/{prefix}_visionipc_camerad").unlink, missing_ok=True)
      os.environ["OPENPILOT_PREFIX"] = prefix
      restore.callback(os.environ.pop, "OPENPILOT_PREFIX", None)
      from msgq.visionipc import VisionIpcClient
      self._client_type = VisionIpcClient
      env = {"HOME": str(tmp), "PARAMS_ROOT": str(tmp / "params"), "OPENPILOT_PREFIX": prefix,
             "DISABLE_WIDE_ROAD": "1", "DISABLE_ROAD": "1"}
      self._process = subprocess.Popen([str(camera_path()), str(os.getpid())], cwd=tmp, env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
      cleanup.callback(reap_child, self._process)
      self._cleanup = cleanup.pop_all()
      self._restore = restore.pop_all()

  def read(self):
    if self._waiting:
      self.start()
      if self._waiting:
        return None
    if self._process is None or self._process.poll() is not None:
      raise RuntimeError("Camera stopped")
    if self._client is None:
      if time.monotonic() < self._retry:
        return None
      self._retry = time.monotonic() + 0.15
      streams = self._client_type.available_streams("camerad", False)
      if not streams:
        return None
      if streams != {CABIN}:
        raise RuntimeError("Unexpected camera streams")
      client = self._client_type("camerad", CABIN, True)
      if not client.connect(False):
        return None
      self._client = client
    return self._client.recv(timeout_ms=0)

  def close(self):
    self._waiting = False
    self._client = None
    self._restore.close()
    if self._process is not None:
      child, self._process = self._process, None
      try:
        if child.poll() is None:
          child.terminate()
      finally:
        # Release IPC files only after the helper exits. Never wait on the render thread.
        SetupCamera._closing = self._reaper.submit(self._cleanup.pop_all().close)
