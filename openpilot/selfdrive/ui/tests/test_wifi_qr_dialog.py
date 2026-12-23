import unittest
from unittest.mock import Mock, patch

from openpilot.selfdrive.ui.layouts.settings import wifi_qr as ui


class TestWifiQRDialog(unittest.TestCase):
  def setUp(self):
    self.state = self.enterContext(patch.object(ui, "ui_state", started=False, ignition=False))
    self.app = self.enterContext(patch.object(ui, "gui_app"))
    self.confirm = self.enterContext(patch.object(ui, "ConfirmDialog"))
    self.enterContext(patch.object(ui, "tr", side_effect=lambda text: text))
    self.manager = Mock()
    self.manager.is_connection_saved.return_value = False

  def prompt(self, payload):
    ui.confirm_connection(self.manager, ui.parse_wifi_qr(payload))
    self.manager.connect_to_network.assert_not_called()
    self.app.push_widget.assert_called_once_with(self.confirm.return_value)
    return self.confirm.call_args.kwargs["callback"]

  def test_own_hotspot(self):
    self.manager.tethering_ssid = "local"
    with patch.object(ui, "alert_dialog") as alert:
      ui.confirm_connection(self.manager, ui.parse_wifi_qr("WIFI:S:local;;"))
      self.app.push_widget.assert_called_once_with(alert.return_value)
    self.confirm.assert_not_called()
    self.manager.connect_to_network.assert_not_called()

  def test_covered_scanner(self):
    dialog = Mock()
    ui.WifiQRDialog._check_camera(dialog)
    dialog._scanner.stop.assert_called_once()
    self.assertIsNone(dialog.frame)

  def test_hidden(self):
    connect = self.prompt("WIFI:T:WPA;S:Home;P:secret123;H:true;;")
    text = self.confirm.return_value.set_text.call_args.args[0]
    self.assertIn("Home", text)
    self.assertNotIn("secret123", text)
    connect(ui.DialogResult.CONFIRM)
    self.manager.connect_to_network.assert_called_once_with("Home", "secret123", hidden=True)

  def test_open_saved(self):
    self.manager.is_connection_saved.return_value = True
    connect = self.prompt("WIFI:S:Guest;T:nopass;;")
    text = self.confirm.return_value.set_text.call_args.args[0]
    self.assertIn("Open network", text)
    self.assertIn("saved connection", text)
    connect(ui.DialogResult.CANCEL)
    self.manager.connect_to_network.assert_not_called()

  def test_ignition(self):
    connect = self.prompt("WIFI:S:Guest;;")
    self.state.ignition = True
    connect(ui.DialogResult.CONFIRM)
    self.manager.connect_to_network.assert_not_called()

  def test_new_saved_connection_requires_another_confirmation(self):
    connect = self.prompt("WIFI:S:Guest;;")
    self.manager.is_connection_saved.return_value = True
    connect(ui.DialogResult.CONFIRM)
    self.manager.connect_to_network.assert_not_called()
    self.assertEqual(self.app.push_widget.call_count, 2)
    self.assertIn("saved connection", self.confirm.return_value.set_text.call_args.args[0])
    self.confirm.call_args.kwargs["callback"](ui.DialogResult.CONFIRM)
    self.manager.connect_to_network.assert_called_once_with("Guest", "", hidden=False)
