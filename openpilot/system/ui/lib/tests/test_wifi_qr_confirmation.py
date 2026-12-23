import json
import socket
import unittest
from unittest.mock import Mock, patch

from openpilot.selfdrive.ui.mici.widgets import button
from openpilot.system.ui.lib import wifi_manager
from openpilot.system.ui.lib.wifi_qr import parse_wifi_qr
from openpilot.system.ui.widgets import DialogResult, network, scroller, wifi_qr


class TestWifiQRConfirmation(unittest.TestCase):
  def setUp(self):
    with patch.object(wifi_manager, "Params", None):
      self.manager = wifi_manager.WifiManager()
    client, self.server = socket.socketpair(type=socket.SOCK_DGRAM)
    self.addCleanup(client.close)
    self.addCleanup(self.server.close)
    client.setblocking(False)
    self.server.setblocking(False)
    self.manager._sock = client
    self.app = self.enterContext(patch.object(wifi_qr, "gui_app"))
    self.enterContext(patch.object(wifi_qr, "tr", side_effect=lambda text: text))
    self.dialog = self.enterContext(patch.object(wifi_qr, "ConfirmDialog"))
    self.enterContext(patch.object(scroller, "NavScroller"))
    self.enterContext(patch.object(button, "GreyBigButton"))
    self.button = self.enterContext(patch.object(button, "BigButton"))

  def assert_no_request(self):
    with self.assertRaises(BlockingIOError):
      self.server.recv(4096)

  def approve(self):
    if self.app.big_ui():
      self.dialog.call_args.kwargs["callback"](DialogResult.CONFIRM)
    else:
      prompt = self.app.push_widget.call_args.args[0]
      self.button.return_value.set_click_callback.call_args.args[0]()
      self.assert_no_request()
      prompt.dismiss.call_args.args[0]()

  def test_hidden_network(self):
    credentials = parse_wifi_qr(r"WIFI:T:WPA;S:Test\;AP;P:pass\;word;H:true;;")
    for big in (True, False):
      for installed in (True, False):
        with self.subTest(big=big, installed=installed):
          self.app.big_ui.return_value = big
          wifi_qr.confirm_wifi_qr(self.manager, credentials, blocked=(lambda: False) if installed else None)
          self.assert_no_request()
          self.approve()
          self.assertEqual(json.loads(self.server.recv(4096)), ["connect", "Test;AP", "pass;word", True])
          self.assert_no_request()

  def test_hidden_wrong_password(self):
    view = Mock(_networks=[])
    self.manager.add_callbacks(need_auth=lambda ssid: network.WifiManagerUI._on_need_auth(view, ssid))
    self.app.big_ui.return_value = True
    wifi_qr.confirm_wifi_qr(self.manager, parse_wifi_qr("WIFI:S:Hidden;P:wrongpass;H:true;;"))
    self.approve()
    self.server.recv(4096)
    self.server.send(json.dumps({"seen": 1, "wrong_password": "Hidden"}).encode())
    self.app.push_widget.reset_mock()
    with patch.object(network, "gui_app", self.app), patch.object(network, "alert_dialog") as error:
      self.manager.process_callbacks()
      self.app.push_widget.assert_called_once_with(error.return_value)
      self.manager.process_callbacks()
      error.assert_called_once()

  def test_ignition_after_replacement_warning(self):
    for big in (True, False):
      with self.subTest(big=big):
        self.app.big_ui.return_value = big
        blocked = Mock(return_value=False)
        self.app.push_widget.reset_mock()
        ssid = "Guest" if big else "Cafe"
        wifi_qr.confirm_wifi_qr(self.manager, parse_wifi_qr(f"WIFI:S:{ssid};;"), blocked=blocked)
        self.server.send(json.dumps({"seen": 0, "saved": [ssid]}).encode())
        self.manager.process_callbacks()
        self.approve()
        self.assert_no_request()
        self.assertEqual(self.app.push_widget.call_count, 2)
        blocked.return_value = True
        self.approve()
        self.assert_no_request()
