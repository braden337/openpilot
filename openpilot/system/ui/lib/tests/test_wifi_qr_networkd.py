import json
import socket
import unittest
from unittest.mock import Mock, patch

from openpilot.system import networkd
from openpilot.system.ui.lib import wifi_manager
from openpilot.system.ui.lib.wifi_qr import parse_wifi_qr


class TestWifiQRNetworkd(unittest.TestCase):
  def setUp(self):
    with patch.object(wifi_manager, "Params", None):
      self.manager = wifi_manager.WifiManager()
    client, self.server = socket.socketpair(type=socket.SOCK_DGRAM)
    self.addCleanup(client.close)
    self.addCleanup(self.server.close)
    client.setblocking(False)
    self.server.settimeout(1)
    self.manager._sock = client

  def test_connect(self):
    for payload, expected in [
      ("WIFI:S:Guest;;", ["connect", "Guest", "", False]),
      (r"WIFI:T:WPA;S:Test\;AP;P:pass\;word;H:true;;", ["connect", "Test;AP", "pass;word", True]),
    ]:
      with self.subTest(ssid=expected[1]):
        credentials = parse_wifi_qr(payload)
        self.manager.connect_to_network(credentials.ssid, credentials.password, hidden=credentials.hidden)
        request = json.loads(self.server.recv(4096))
        self.assertEqual(request, expected)
        daemon = Mock()
        networkd.Networkd.do_connect(daemon, *request[1:])
        settings = daemon.ctrl.add_network.call_args.args[0]
        self.assertEqual(settings["scan_ssid"], "1" if credentials.hidden else "0")
        self.assertEqual("psk" in settings, bool(credentials.password))
        self.assertEqual(networkd.get_password(daemon.select.call_args.args[2]), credentials.password)

  def test_wrong_password(self):
    need_auth = Mock()
    self.manager.add_callbacks(need_auth=need_auth)
    credentials = parse_wifi_qr("WIFI:T:WPA;S:Workshop;P:wrongpass;;")
    self.manager.connect_to_network(credentials.ssid, credentials.password)
    self.server.recv(4096)
    self.server.send(json.dumps({"seen": 1, "wrong_password": credentials.ssid}).encode())
    self.manager.process_callbacks()
    need_auth.assert_called_once_with(credentials.ssid)
