import unittest
from unittest.mock import Mock, patch

from openpilot.selfdrive.ui.mici.layouts.settings.network import network_layout as layout, wifi_ui
from openpilot.selfdrive.ui.mici.layouts.settings.network.esim_ui import EsimUI
from openpilot.selfdrive.ui.mici.widgets import button, dialog as dialogs, qr_scanner as scanner
from openpilot.system.ui.widgets import wifi_qr as qr
from openpilot.system.ui.lib.wifi_qr import WifiCredentials, parse_wifi_qr


class TestMiciWifiQR(unittest.TestCase):
  def setUp(self):
    self.state = self.enterContext(patch.object(scanner, "ui_state", started=False, ignition=False))
    self.enterContext(patch.object(layout, "ui_state", self.state))
    self.manager = Mock()
    self.manager.is_connection_saved.return_value = False
    self.app = self.enterContext(patch.object(qr, "gui_app"))
    self.app.big_ui.return_value = False
    self.enterContext(patch.object(qr, "tr", side_effect=lambda text: text))
    self.card = self.enterContext(patch.object(button, "GreyBigButton"))
    self.button = self.enterContext(patch.object(button, "BigButton"))
    self.scroller = Mock(items=[])
    self.scroller.add_widget.side_effect = self.scroller.items.append
    self.enterContext(patch.object(layout.NavScroller, "__init__", lambda widget: setattr(widget, "_scroller", self.scroller)))

  def prompt(self, credentials):
    layout.NetworkLayoutMici._confirm_wifi(Mock(_wifi_manager=self.manager), credentials)
    dialog = self.app.push_widget.call_args.args[0]
    dialog.dismiss = Mock()
    self.button.return_value.set_click_callback.call_args.args[0]()
    self.manager.connect_to_network.assert_not_called()
    return dialog.dismiss.call_args.args[0]

  def test_own_hotspot(self):
    self.manager.tethering_ssid = "local"
    view = Mock(_wifi_manager=self.manager)
    with patch.object(dialogs, "BigDialog") as alert:
      layout.NetworkLayoutMici._confirm_wifi(view, WifiCredentials("local", ""))
      self.app.push_widget.assert_called_once_with(alert.return_value)
    self.manager.connect_to_network.assert_not_called()

  def test_hidden(self):
    confirm = self.prompt(parse_wifi_qr("WIFI:S:Home;T:WPA;P:secret123;H:true;;"))
    self.card.assert_called_once_with("Home", "secured network", scroll=True)
    confirm()
    self.manager.connect_to_network.assert_called_once_with("Home", "secret123", hidden=True)

  def test_open_saved(self):
    self.manager.is_connection_saved.return_value = True
    confirm = self.prompt(WifiCredentials("Guest", ""))
    self.card.assert_called_once_with("Guest", "open network", scroll=True)
    self.button.assert_called_once_with("connect", "replaces saved login")
    confirm()
    self.manager.connect_to_network.assert_called_once_with("Guest", "", hidden=False)

  def test_ignition_during_dismiss(self):
    confirm = self.prompt(WifiCredentials("Guest", ""))
    self.state.ignition = True
    confirm()
    self.manager.connect_to_network.assert_not_called()

  def test_saved_while_prompt_open(self):
    confirm = self.prompt(WifiCredentials("Guest", ""))
    self.manager.is_connection_saved.return_value = True
    confirm()
    self.manager.connect_to_network.assert_not_called()
    self.assertEqual(self.app.push_widget.call_count, 2)
    self.button.assert_called_with("connect", "replaces saved login")

  def test_wrong_password_without_network_row(self):
    view = Mock(_scroller=self.scroller, _networks={"Listed": Mock()})
    row = Mock(spec=wifi_ui.WifiButton, network=Mock(ssid="Listed"))
    self.scroller.items.extend([row, Mock(spec=wifi_ui.WifiButton, network=Mock(ssid="Hidden"))])
    with patch.object(wifi_ui, "gui_app", self.app), patch.object(wifi_ui, "BigDialog") as error:
      wifi_ui.WifiUIMici._on_need_auth(view, "Listed")
      row.set_wrong_password.assert_called_once()
      self.app.push_widget.assert_not_called()
      wifi_ui.WifiUIMici._on_need_auth(view, "Hidden")
      self.app.push_widget.assert_called_once_with(error.return_value)

  def test_list_order(self):
    with patch.object(wifi_ui, "ScanningButton", return_value=Mock()):
      for prefix in ([], [Mock()]):
        self.scroller.items.clear()
        view = wifi_ui.WifiUIMici(self.manager, *prefix)
        buttons = [Mock(spec=wifi_ui.WifiButton, network=Mock(ssid=ssid)) for ssid in ("a", "b")]
        self.scroller.items.extend(buttons)
        view._networks = {btn.network.ssid: btn.network for btn in buttons}
        view._update_buttons(re_sort=True)
        view._update_buttons(re_sort=True)
        self.assertEqual(self.scroller.items, [*prefix, *buttons, view._scanning_btn])
        view._move_network_to_front("b")
        self.scroller.move_item.assert_called_with(len(prefix) + 1, len(prefix))

  def test_scanner_retries_and_reuses_dialog(self):
    self.enterContext(patch.object(scanner, "gui_app", self.app))
    error = self.enterContext(patch.object(scanner, "BigDialog"))
    dialog = Mock()
    create = self.enterContext(patch.object(scanner, "QRScannerDialog", side_effect=[OSError(), dialog]))
    scan = scanner.qr_scan_callback(parse_wifi_qr, Mock(), "invalid")
    create.assert_not_called()
    scan()
    self.app.push_widget.assert_called_once_with(error.return_value)
    scan()
    self.app.push_widget.assert_called_with(dialog)
    self.state.ignition = True
    scan()
    self.assertEqual(self.app.push_widget.call_count, 2)
    self.state.ignition = False
    scan()
    self.assertEqual(self.app.push_widget.call_count, 3)
    self.app.push_widget.assert_called_with(dialog)
    self.assertEqual(create.call_count, 2)

  def test_scanner_routes_only_matching_payloads(self):
    wifi = "WIFI:S:Guest;;"
    lpa = "LPA:1$example.com$TEST"
    self.enterContext(patch.object(scanner.NavWidget, "__init__", return_value=None))
    self.enterContext(patch.object(scanner.NavWidget, "_update_state"))
    self.enterContext(patch.object(scanner.NavWidget, "is_dismissing", False))
    self.enterContext(patch.object(scanner.NavWidget, "set_rect"))
    self.enterContext(patch.object(scanner, "CabinCameraView"))
    app = self.enterContext(patch.object(scanner, "gui_app", width=536, height=240))
    clock = self.enterContext(patch.object(scanner.rl, "get_time"))
    for parse, valid, invalid in ((parse_wifi_qr, wifi, lpa), (EsimUI._validate_lpa, lpa, wifi)):
      with self.subTest(valid=valid):
        callback = Mock()
        dialog = scanner.QRScannerDialog(parse, callback, "invalid")
        dialog.dismiss = Mock()
        app.get_active_widget.return_value = dialog
        worker = dialog._scanner
        worker.start(1.0)
        self.addCleanup(worker.stop)
        self.enterContext(patch.object(worker, "poll", side_effect=[invalid, valid]))
        clock.return_value = 1.0
        dialog._update_state()
        dialog.dismiss.assert_not_called()
        clock.return_value += worker.INVALID_CODE_DURATION_S
        dialog._update_state()
        callback.assert_not_called()
        dialog.dismiss.call_args.args[0]()
        callback.assert_called_once_with(parse(valid))
