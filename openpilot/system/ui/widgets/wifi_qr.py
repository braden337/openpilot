from collections.abc import Callable

from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.wifi_manager import WifiManager
from openpilot.system.ui.lib.wifi_qr import WifiCredentials
from openpilot.system.ui.widgets import DialogResult
from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog, alert_dialog


def show_wifi_error(message: str):
  if gui_app.big_ui():
    gui_app.push_widget(alert_dialog(message))
  else:
    from openpilot.selfdrive.ui.mici.widgets.dialog import BigDialog
    gui_app.push_widget(BigDialog("", message))


def confirm_wifi_qr(manager: WifiManager, credentials: WifiCredentials, *, blocked: Callable[[], bool] | None = None):
  """First boot has no driving state. Installed settings must also check it after dismissal."""
  if blocked and blocked():
    return
  ssid = credentials.ssid
  if ssid == manager.tethering_ssid:
    show_wifi_error(tr("Cannot join this device’s own hotspot."))
    return
  saved = manager.is_connection_saved(ssid)

  def connect():
    if blocked and blocked():
      return
    # A profile saved while the prompt was open needs an explicit replacement warning.
    if not saved and manager.is_connection_saved(ssid):
      confirm_wifi_qr(manager, credentials, blocked=blocked)
      return
    manager.connect_to_network(ssid, credentials.password, hidden=credentials.hidden)

  if gui_app.big_ui():
    text = tr('Connect to "{}"?').format(ssid)
    if not credentials.password:
      text += "\n" + tr("Open network")
    if saved:
      text += "\n" + tr("Joining this network will replace the saved connection.")
    # Keep the SSID out of the dialog's HTML parser.
    dialog = ConfirmDialog("", tr("Connect"), callback=lambda result: connect() if result == DialogResult.CONFIRM else None)
    dialog.set_text(text)
    gui_app.push_widget(dialog)
  else:
    from openpilot.selfdrive.ui.mici.widgets.button import BigButton, GreyBigButton
    from openpilot.system.ui.widgets.scroller import NavScroller

    prompt = NavScroller()
    network = GreyBigButton(ssid, tr("secured network") if credentials.password else tr("open network"), scroll=True)
    button = BigButton(tr("connect"), tr("replaces saved login") if saved else "")
    button.set_click_callback(lambda: prompt.dismiss(connect))
    prompt._scroller.add_widgets([network, button])
    gui_app.push_widget(prompt)
