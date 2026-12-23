import unittest

from openpilot.system.ui.lib.wifi_qr import WifiCredentials, parse_wifi_qr


class TestWifiQR(unittest.TestCase):
  def test_personal(self):
    for auth in ("T:WPA;", "T:wPa2;", "T:WPA-PSK;", "T:wpa2-psk;", "T:;", ""):
      with self.subTest(auth=auth):
        result = parse_wifi_qr(f"WIFI:{auth}S:Café;P:  abcdef  ;H:True;;")
        self.assertEqual(result, WifiCredentials("Café", "  abcdef  ", True))

  def test_open(self):
    for auth in ("T:nopass;", "T:NOPASS;P:;", "T:;", ""):
      with self.subTest(auth=auth):
        self.assertEqual(parse_wifi_qr(f"WIFI:S:Guest;{auth};"), WifiCredentials("Guest", ""))
    self.assertEqual(parse_wifi_qr("WIFI:H:true;S:Hidden;;"), WifiCredentials("Hidden", "", True))

  def test_escapes(self):
    payload = r'WIFI:P:pass\;word\,\:\\\";S:a\;b\:c\,d\\;T:WPA;H:false;;'
    self.assertEqual(parse_wifi_qr(payload), WifiCredentials("a;b:c,d\\", 'pass;word,:\\"'))

  def test_limits(self):
    ssid = "é" * 16
    for password in ("12345678", "x" * 63, "aB09" * 16):
      self.assertEqual(parse_wifi_qr(f"WIFI:S:{ssid};P:{password};"), WifiCredentials(ssid, password))
    for password in ("", "1234567", "g" * 64, "a" * 65, "1234567\n", "1234567é"):
      with self.assertRaises(ValueError):
        parse_wifi_qr(f"WIFI:T:WPA;S:test;P:{password};;")
    for name in ("", ssid + "a", "x" * 33, "a\x00b", "a\nb"):
      with self.assertRaises(ValueError):
        parse_wifi_qr(f"WIFI:S:{name};;")

  def test_unsupported_security(self):
    for auth in ("WEP", "SAE", "WPA3", "WPA2-EAP", "nopass", "unknown"):
      with self.subTest(auth=auth), self.assertRaises(ValueError):
        parse_wifi_qr(f"WIFI:T:{auth};S:test;P:password;;")
    for key in ("E", "I", "A", "PH2"):
      with self.subTest(key=key), self.assertRaises(ValueError):
        parse_wifi_qr(f"WIFI:S:test;{key}:enterprise;P:password;;")

  def test_malformed(self):
    for payload in ("password", "https://example.com", "WIFI:", "WIFI:T:nopass;;", "WIFI:S:test", "WIFI:S:test\\",
                    r"WIFI:S:test\q;;", "WIFI:S:test;H:yes;;", "WIFI:S:test;bad;;", "WIFI:S:test;T:WPA;;",
                    "WIFI:S:test;;P:password;;", "WIFI:S:test;S:test;;", "WIFI:S:test;P:password;P:;;", "WIFI:S:test;T:WPA;T:nopass;;",
                    "WIFI:S:test;H:true;H:false;;"):
      with self.subTest(payload=payload), self.assertRaises(ValueError):
        parse_wifi_qr(payload)

  def test_password_redaction(self):
    payload = "WIFI:S:test;P:secret123;;"
    self.assertNotIn("secret123", repr(parse_wifi_qr(payload)))
    with self.assertRaises(ValueError) as error:
      parse_wifi_qr("WIFI:T:WEP;S:test;P:secret123;;")
    self.assertNotIn("secret123", str(error.exception))
