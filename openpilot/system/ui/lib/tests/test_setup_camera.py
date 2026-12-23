import os
import subprocess
import sys
import tempfile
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
    self.addCleanup(self.cam.close)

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
    self.child.terminate.assert_called_once()
    self.assertFalse(kwargs["cwd"].exists())
    self.assertFalse((self.root / ("msgq_" + prefix)).exists())
    self.assertNotIn("OPENPILOT_PREFIX", os.environ)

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
    self.child.kill.assert_called_once()
