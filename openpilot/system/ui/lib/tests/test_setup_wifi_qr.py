import unittest
from unittest.mock import Mock, patch

from openpilot.system.ui import setup_wifi_qr as ui
from openpilot.system.ui.lib.wifi_qr import WifiCredentials


class TestSetupWifiScanner(unittest.TestCase):
  def setUp(self):
    self.app = self.enterContext(patch.object(ui, "gui_app"))
    self.clock = self.enterContext(patch.object(ui, "time")).monotonic
    self.clock.return_value = 1.
    self.enterContext(patch.object(ui, "Button"))
    self.enterContext(patch.object(ui, "tr", side_effect=lambda text: text))
    self.camera = self.enterContext(patch.object(ui, "SetupCamera")).return_value
    self.dialog = ui.SetupWifiScanner(Mock())
    self.app.get_active_widget.return_value = self.dialog
    self.enterContext(patch.object(self.dialog, "draw_preview"))
    self.enterContext(patch.object(self.dialog, "dismiss", side_effect=self.dialog.hide_event))
    self.addCleanup(self.dialog.close)

  def test_cancel(self):
    self.dialog.show_event()
    self.dialog.dismiss()
    self.app.remove_nav_stack_tick.assert_called_once_with(self.dialog.tick)
    self.camera.close.assert_called_once()
    self.assertFalse(self.dialog.decoder.active(2.))

  def test_covered_or_expired(self):
    for covered in (True, False):
      with self.subTest(covered=covered):
        dialog = ui.SetupWifiScanner(Mock())
        self.clock.return_value = 1.
        dialog.show_event()
        self.app.get_active_widget.return_value = None if covered else dialog
        self.clock.return_value = 2. if covered else 31.
        dialog.tick()
        self.assertTrue(dialog.closed)
        self.assertFalse(dialog.failed)
        dialog.hide_event()
        self.camera.close.assert_called_once()
        self.camera.reset_mock()

  def test_start_failure(self):
    self.camera.start.side_effect = OSError()
    self.dialog.show_event()
    with patch.object(ui, "show_wifi_error") as error:
      self.dialog._render(ui.rl.Rectangle(0, 0, 2160, 1080))
      error.assert_called_once()
    self.camera.read.assert_not_called()
    self.camera.close.assert_called_once()

  def test_stalled_camera(self):
    self.dialog.show_event()
    self.camera.read.return_value = None
    self.clock.return_value = 10.
    self.dialog._render(ui.rl.Rectangle(0, 0, 2160, 1080))
    self.assertTrue(self.dialog.failed)
    self.camera.close.assert_called_once()

  def test_invalid_then_valid(self):
    self.dialog.show_event()
    with patch.object(self.dialog.decoder, "poll", side_effect=["invalid", "WIFI:S:Guest;;"]), patch.object(ui, "confirm_wifi_qr") as confirm:
      self.dialog._render(ui.rl.Rectangle(0, 0, 2160, 1080))
      self.camera.close.assert_not_called()
      confirm.assert_not_called()
      self.clock.return_value = 3.
      self.dialog._render(ui.rl.Rectangle(0, 0, 2160, 1080))
      self.camera.close.assert_called_once()
      self.assertIsNone(self.dialog.frame)
      confirm.assert_called_once_with(self.dialog.manager, WifiCredentials("Guest", ""))
      self.dialog.manager.connect_to_network.assert_not_called()
