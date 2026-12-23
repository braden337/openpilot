import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from openpilot.common import qrcode
from openpilot.selfdrive.ui.qr_scanner import CabinScanner


class TestQRScanner(unittest.TestCase):
  def setUp(self):
    self.values = {"DisableDriverCameraIR": False, "IsDriverViewEnabled": False}
    self.params = Mock()
    self.params.get_bool.side_effect = self.values.__getitem__
    self.params.put_bool.side_effect = lambda key, value, block: self.values.update({key: value})
    self.state = SimpleNamespace(started=False, ignition=False, params=self.params)
    self.view = Mock(frame=None)
    self.scanner = CabinScanner(self.state, self.view)
    self.addCleanup(self.scanner.stop)
    self.frame = SimpleNamespace(data=bytearray(range(8)), width=3, height=2, stride=4)

  def test_lifecycle(self):
    for key in self.values:
      self.values[key] = True
      original = self.values.copy()
      self.scanner.start(1)
      self.assertTrue(all(self.values.values()))
      self.assertTrue(self.scanner.active(2))
      self.assertFalse(self.scanner.active(1 + self.scanner.TIMEOUT_S))
      self.assertEqual(self.values, original)
      self.values[key] = False
    self.scanner.start(1)
    self.state.started = True
    self.assertFalse(self.scanner.check(2, visible=True))
    self.scanner.stop()
    self.assertFalse(any(self.values.values()))

  def test_interruption(self):
    for reason in ("ignition", "overlay"):
      with self.subTest(reason=reason):
        self.state.ignition = False
        self.scanner.start(1)
        self.view.frame = self.frame
        self.state.ignition = reason == "ignition"
        self.assertFalse(self.scanner.check(2, visible=reason != "overlay"))
        self.assertIsNone(self.view.frame)
        self.assertFalse(self.scanner.camera_error)
        self.assertFalse(any(self.values.values()))
        self.assertFalse(self.scanner.check(3, visible=True))

  def test_blocked_start(self):
    self.state.ignition = True
    self.scanner.start(1)
    self.assertFalse(self.scanner.check(2, visible=True))
    self.params.put_bool.assert_not_called()
    self.view.client.recv.assert_not_called()

  def test_timeout(self):
    for frame in (None, self.frame):
      self.scanner.start(1)
      self.view.frame = frame
      self.assertFalse(self.scanner.check(31, True))
      self.assertFalse(self.scanner.check(32, True))
      self.assertEqual(self.scanner.camera_error, frame is None)
      self.assertIsNone(self.view.frame)
      self.assertFalse(any(self.values.values()))

  def test_shutdown_cleanup(self):
    with patch("atexit.register") as register, patch("atexit.unregister") as unregister:
      self.scanner.start(1)
      register.assert_called_once_with(self.scanner.stop)
      register.call_args.args[0]()
      unregister.assert_called_once_with(self.scanner.stop)
      self.assertFalse(any(self.values.values()))
      self.scanner.stop()
      self.assertEqual(self.params.put_bool.call_count, 4)

  def test_reopen_discards_invalid_hint_and_queued_frame(self):
    self.scanner.start(1)
    with patch.object(self.scanner, "poll", return_value="bad"):
      self.assertIsNone(self.scanner.scan(None, 1, int))
    self.scanner.start(1.1)
    self.assertEqual(self.scanner.invalid_until, 0)
    self.view.client.recv.assert_called_with(timeout_ms=0)
    self.assertEqual(self.view.client.recv.call_count, 2)

  def test_expired_poll_releases_camera(self):
    self.scanner.start(1)
    self.assertIsNone(self.scanner.poll(None, 31))
    self.assertFalse(any(self.values.values()))

  def test_invalid_then_valid(self):
    self.scanner.start(1)
    with patch.object(self.scanner, "poll", side_effect=["invalid", "42"]) as poll:
      self.assertIsNone(self.scanner.scan(None, 1, int))
      self.assertIsNone(self.scanner.scan(None, 1.1, int))
      poll.assert_called_once()
      self.assertEqual(self.scanner.scan(None, 3, int), 42)
      self.assertFalse(any(self.values.values()))
      self.assertFalse(self.scanner.active(3))

  def test_partial_start(self):
    self.params.get_bool.side_effect = [False, RuntimeError()]
    with self.assertRaises(RuntimeError):
      self.scanner.start(1)
    self.assertFalse(any(self.values.values()))

  @patch("openpilot.system.ui.lib.qr_scanner._decoder")
  def test_copy_and_throttle(self, decoder):
    self.scanner.start(1)
    task = decoder.submit.return_value
    task.done.return_value = False
    self.scanner.poll(self.frame, 1)
    self.frame.data[:] = bytes(8)
    np.testing.assert_array_equal(decoder.submit.call_args.args[1], [[0, 1, 2], [4, 5, 6]])
    self.scanner.poll(self.frame, 2)
    decoder.submit.assert_called_once()
    task.done.return_value = True
    task.result.return_value = "result"
    self.assertEqual(self.scanner.poll(None, 2), "result")
    self.assertIsNone(self.scanner.poll(self.frame, 2))
    self.scanner.poll(self.frame, 2.1)
    self.assertEqual(decoder.submit.call_count, 2)

  @patch("openpilot.system.ui.lib.qr_scanner._decoder")
  def test_cancel_and_reopen(self, decoder):
    self.scanner.start(1)
    self.scanner.poll(self.frame, 1)
    task = decoder.submit.return_value
    task.cancel.return_value = False
    self.scanner.stop()
    task.cancel.assert_called_once()
    self.scanner.poll(self.frame, 2)
    decoder.submit.assert_called_once()
    self.scanner.start(3)
    self.assertIsNone(self.scanner.poll(None, 3))
    task.result.assert_not_called()

  @patch("openpilot.system.ui.lib.qr_scanner._decoder")
  def test_bad_frame_and_decoder_error(self, decoder):
    self.scanner.start(1)
    self.scanner.poll(None, 1)
    self.frame.data = b""
    self.scanner.poll(self.frame, 1)
    decoder.submit.assert_not_called()
    self.frame.data = bytes(8)
    self.scanner.poll(self.frame, 2)
    decoder.submit.return_value.result.side_effect = ValueError()
    self.assertIsNone(self.scanner.poll(self.frame, 3))
    self.scanner.poll(self.frame, 4)
    self.assertEqual(decoder.submit.call_count, 2)

  def test_decode_cabin_frame(self):
    payload = "LPA:1$rsp.example.com$TEST"
    modules = np.pad(qrcode._Qr(3, payload.encode()).modules, 4)
    gray = np.kron(1 - modules, np.ones((6, 6), dtype=np.uint8)).astype(np.uint8) * 255
    height, width = gray.shape
    frame = SimpleNamespace(data=np.pad(gray, ((0, 0), (0, 8))), width=width, height=height, stride=width + 8)
    self.scanner.start(1)
    self.scanner.poll(frame, 1)
    self.scanner._pending.result(timeout=5)
    self.assertEqual(self.scanner.poll(frame, 2), payload)
