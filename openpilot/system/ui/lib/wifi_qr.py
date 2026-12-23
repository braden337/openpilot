import string
from dataclasses import dataclass, field


@dataclass(frozen=True)
class WifiCredentials:
  ssid: str
  password: str = field(repr=False)
  hidden: bool = False


def _parse_fields(payload: str) -> dict[str, str]:
  if not payload.startswith("WIFI:"):
    raise ValueError("Not a Wi-Fi QR code")

  fields: dict[str, str] = {}
  part = []
  escaped = False
  for index, char in enumerate(payload[5:], start=5):
    if escaped:
      if char not in '\\;,:"':
        raise ValueError("Invalid Wi-Fi escape")
      part.append(char)
      escaped = False
    elif char == "\\":
      escaped = True
    elif char == ";":
      if not part:
        if index != len(payload) - 1:
          raise ValueError("Unexpected data after Wi-Fi terminator")
        break
      key, sep, value = "".join(part).partition(":")
      if not sep or key in fields:
        raise ValueError("Invalid Wi-Fi field")
      # Reject enterprise fields even when the authentication type is absent.
      if key not in ("S", "T", "P", "H"):
        raise ValueError("Unsupported Wi-Fi field")
      fields[key] = value
      part.clear()
    else:
      part.append(char)

  if escaped or part:
    raise ValueError("Incomplete Wi-Fi QR code")
  return fields


def parse_wifi_qr(payload: str) -> WifiCredentials:
  """Parse a WIFI: payload for WifiManager. An empty password denotes an open network."""
  fields = _parse_fields(payload)
  ssid = fields.get("S", "")
  if not ssid.isprintable() or not 1 <= len(ssid.encode("utf-8")) <= 32:
    raise ValueError("Invalid Wi-Fi network name")

  hidden = fields.get("H", "false").lower()
  if hidden not in ("true", "false"):
    raise ValueError("Invalid hidden network flag")

  password = fields.get("P", "")
  security = fields.get("T", "").upper() or ("WPA" if password else "NOPASS")
  if security == "NOPASS":
    if password:
      raise ValueError("Unexpected password for open network")
  elif security in ("WPA", "WPA2", "WPA-PSK", "WPA2-PSK"):
    passphrase = 8 <= len(password) <= 63 and password.isascii() and password.isprintable()
    raw_psk = len(password) == 64 and all(char in string.hexdigits for char in password)
    if not (passphrase or raw_psk):
      raise ValueError("Invalid Wi-Fi password")
  else:
    raise ValueError("Unsupported Wi-Fi security")

  return WifiCredentials(ssid, password, hidden == "true")
