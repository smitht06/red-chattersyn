"""PyInstaller runtime hook of the Mac App Store build only: chattersyn.spec adds it when
CHATTERSYN_APP_STORE=1. It runs before the app starts.

1. It turns on the App Store edition (chattersyn.edition). Nothing else at run time
   can do that.
2. It points OpenSSL's default CA file at certifi's, inside the bundle. The bundled
   OpenSSL looks for CA certificates in the build machine's folder (Homebrew's or
   python.org's). The App Sandbox can't read that folder, and users' Macs don't have
   it. Without this, websockets (Twitch IRC and EventSub) fails every TLS handshake.
   httpx and gRPC carry their own CA files.
"""

import os

import certifi

import chattersyn.edition as e

e.APP_STORE = True
os.environ["SSL_CERT_FILE"] = certifi.where()
