import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from openpilot.system.ui import setup_camera as camera


class TestSetupCamera(unittest.TestCase):
  def setUp(self):
    self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
    dist = self.root / "agnos-apps"
    dist.mkdir()
    (dist / "setup").touch()
    (self.root / "setup").symlink_to(dist / "setup")
    self.helper = dist / "setup_camera"
    self.enterContext(patch.object(sys, "argv", [str(self.root / "setup")]))
    self.enterContext(patch.object(camera, "SHM_ROOT", self.root))
    self.enterContext(patch.dict(os.environ, {}, clear=True))
    self.client = Mock()
    self.enterContext(patch.dict(sys.modules, {"msgq.visionipc": Mock(VisionIpcClient=self.client)}))
    self.launch = self.enterContext(patch.object(subprocess, "Popen"))
    self.child = self.launch.return_value
    self.child.poll.return_value = None
    self.cam = camera.SetupCamera()
    self.enterContext(patch.object(camera.SetupCamera, "_closing", None))
    self.addCleanup(self.wait_for_cleanup)
    self.addCleanup(self.cam.close)

  def wait_for_cleanup(self):
    if camera.SetupCamera._closing is not None:
      camera.SetupCamera._closing.result(timeout=5)

  def test_missing_helper(self):
    self.assertFalse(camera.camera_available())
    with self.assertRaises(RuntimeError):
      self.cam.start()
    self.launch.assert_not_called()

  def test_cabin_only(self):
    self.helper.touch(mode=0o755)
    self.cam.start()
    args, kwargs = self.launch.call_args
    self.assertEqual(args[0], [str(self.helper), str(os.getpid())])
    env = kwargs["env"]
    self.assertEqual(env["DISABLE_ROAD"], "1")
    self.assertEqual(env["DISABLE_WIDE_ROAD"], "1")
    self.assertNotIn("PYTHONPATH", env)
    prefix = os.environ["OPENPILOT_PREFIX"]
    self.assertEqual(env["OPENPILOT_PREFIX"], prefix)
    self.client.available_streams.return_value = {camera.CABIN}
    self.assertIs(self.cam.read(), self.client.return_value.recv.return_value)
    self.cam.close()
    self.wait_for_cleanup()
    self.child.terminate.assert_called_once()
    self.assertFalse(kwargs["cwd"].exists())
    self.assertFalse((self.root / ("msgq_" + prefix)).exists())
    self.assertNotIn("OPENPILOT_PREFIX", os.environ)

  def test_reopen_during_shutdown(self):
    self.helper.touch(mode=0o755)
    release = threading.Event()
    self.addCleanup(release.set)
    self.child.wait.side_effect = lambda timeout: release.wait(timeout)
    self.cam.start()
    self.cam.close()
    self.assertNotIn("OPENPILOT_PREFIX", os.environ)
    self.assertFalse(camera.SetupCamera._closing.done())
    other = camera.SetupCamera()
    self.addCleanup(other.close)
    other.start()
    self.assertIsNone(other.read())
    self.launch.assert_called_once()
    release.set()
    self.wait_for_cleanup()
    self.assertNotIn("OPENPILOT_PREFIX", os.environ)
    self.client.available_streams.return_value = set()
    self.assertIsNone(other.read())
    self.assertEqual(self.launch.call_count, 2)

  def test_cancel_while_waiting(self):
    closing = camera.Future()
    camera.SetupCamera._closing = closing
    self.cam.start()
    self.cam.close()
    closing.set_result(None)
    with self.assertRaisesRegex(RuntimeError, "Camera stopped"):
      self.cam.read()
    self.launch.assert_not_called()

  def test_reap_timeout_prevents_overlap(self):
    self.helper.touch(mode=0o755)
    self.cam.start()
    self.child.wait.side_effect = subprocess.TimeoutExpired("setup_camera", 2)
    self.cam.close()
    with self.assertRaises(subprocess.TimeoutExpired):
      self.wait_for_cleanup()
    with self.assertRaisesRegex(RuntimeError, "Previous camera did not stop"):
      camera.SetupCamera().start()
    self.launch.assert_called_once()
    self.child.kill.assert_called_once()
    self.assertEqual(self.child.wait.call_count, 2)
    camera.SetupCamera._closing = None

  def test_launch_failure(self):
    self.helper.touch(mode=0o755)
    self.launch.side_effect = OSError
    with self.assertRaises(OSError):
      self.cam.start()
    self.assertNotIn("OPENPILOT_PREFIX", os.environ)
    self.assertFalse(list(self.root.glob("msgq_*")))
    self.assertFalse(self.launch.call_args.kwargs["cwd"].exists())

  def test_unexpected_stream_and_hung_child(self):
    self.helper.touch(mode=0o755)
    self.cam.start()
    self.client.available_streams.return_value = {0, camera.CABIN}
    with self.assertRaises(RuntimeError):
      self.cam.read()
    self.client.assert_not_called()
    self.child.wait.side_effect = [subprocess.TimeoutExpired("setup_camera", 2), 0]
    self.cam.close()
    self.cam.close()
    self.wait_for_cleanup()
    self.child.kill.assert_called_once()
