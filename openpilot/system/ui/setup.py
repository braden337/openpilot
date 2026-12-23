#!/usr/bin/env python3
import sys

from openpilot.system.ui.lib.application import gui_app
import openpilot.system.ui.tici_setup as tici_setup
import openpilot.system.ui.mici_setup as mici_setup


def main():
  if sys.argv[1:] == ["--check-qr"]:
    from msgq.visionipc import VisionIpcClient
    from openpilot.system.ui.setup_camera import camera_available
    from openpilot.system.ui.lib.wifi_qr import parse_wifi_qr
    if not camera_available() or not callable(VisionIpcClient) or parse_wifi_qr("WIFI:S:test;;").ssid != "test":
      raise RuntimeError("Incomplete Wi-Fi QR bundle")
    return

  if gui_app.big_ui():
    tici_setup.main()
  else:
    mici_setup.main()


if __name__ == "__main__":
  main()
