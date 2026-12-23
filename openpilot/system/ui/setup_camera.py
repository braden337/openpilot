"""AGNOS setup only. No Params, manager, hardware state daemon or external Python."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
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


def stop_child(child: subprocess.Popen):
  if child.poll() is None:
    child.terminate()
    try:
      child.wait(timeout=2)
    except subprocess.TimeoutExpired:
      child.kill()
      child.wait()


class SetupCamera:
  def __init__(self):
    self._cleanup = ExitStack()
    self._client = None
    self._process: subprocess.Popen | None = None
    self._retry = 0.

  def start(self):
    if not camera_available() or "OPENPILOT_PREFIX" in os.environ or self._process is not None:
      raise RuntimeError("Setup camera unavailable")
    with ExitStack() as cleanup:
      # The client and server must use the same isolated socket and msgq paths.
      tmp = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix="setupqr_", dir="/tmp")))
      prefix = tmp.name
      shm = SHM_ROOT / ("msgq_" + prefix)
      shm.mkdir(mode=0o700)
      cleanup.callback(shutil.rmtree, shm)
      cleanup.callback(Path(f"/tmp/{prefix}_visionipc_camerad").unlink, missing_ok=True)
      os.environ["OPENPILOT_PREFIX"] = prefix
      cleanup.callback(os.environ.pop, "OPENPILOT_PREFIX", None)
      from msgq.visionipc import VisionIpcClient
      self._client_type = VisionIpcClient
      env = {"HOME": str(tmp), "PARAMS_ROOT": str(tmp / "params"), "OPENPILOT_PREFIX": prefix,
             "DISABLE_WIDE_ROAD": "1", "DISABLE_ROAD": "1"}
      self._process = subprocess.Popen([str(camera_path()), str(os.getpid())], cwd=tmp, env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
      cleanup.callback(stop_child, self._process)
      self._cleanup = cleanup.pop_all()

  def read(self):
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
    self._client = None
    self._cleanup.close()
    self._process = None
