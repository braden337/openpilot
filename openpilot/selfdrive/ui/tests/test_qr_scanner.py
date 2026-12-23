import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from openpilot.common import qrcode
from openpilot.selfdrive.ui.qr_scanner import QRScanner


class TestQRScanner(unittest.TestCase):
  def setUp(self):
    self.values = {"DisableDriverCameraIR": False, "IsDriverViewEnabled": False}
    self.params = Mock()
    self.params.get_bool.side_effect = self.values.__getitem__
    self.params.put_bool.side_effect = lambda key, value, block: self.values.update({key: value})
    self.scanner = QRScanner(self.params)
    self.addCleanup(self.scanner.stop)
    self.frame = SimpleNamespace(data=bytearray(range(8)), width=3, height=2, stride=4)

  def test_lifecycle(self):
    for key in self.values:
      self.values[key] = True
      original = self.values.copy()
      self.scanner.start(1)
      self.assertTrue(all(self.values.values()))
      self.assertTrue(self.scanner.active(2, started=False))
      self.assertFalse(self.scanner.active(1 + self.scanner.TIMEOUT_S, started=False))
      self.assertEqual(self.values, original)
      self.values[key] = False
    self.scanner.start(1)
    self.assertFalse(self.scanner.active(2, started=True))
    self.scanner.stop()
    self.assertFalse(any(self.values.values()))

  def test_partial_start(self):
    self.params.get_bool.side_effect = [False, RuntimeError()]
    with self.assertRaises(RuntimeError):
      self.scanner.start(1)
    self.assertFalse(any(self.values.values()))

  @patch("openpilot.selfdrive.ui.qr_scanner._decoder")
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

  @patch("openpilot.selfdrive.ui.qr_scanner._decoder")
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

  @patch("openpilot.selfdrive.ui.qr_scanner._decoder")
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
