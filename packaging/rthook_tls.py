"""PyInstaller runtime hook of every frozen build: chattersyn.spec adds it to each one.
It runs before the app starts.

It points OpenSSL's default CA file at certifi's, inside the bundle. The bundled OpenSSL
looks for CA certificates in the build machine's folder (python.org's on CI's Mac),
which users' computers may not have. Without this, websockets (Twitch chat and EventSub)
fails every TLS handshake there with CERTIFICATE_VERIFY_FAILED. httpx and gRPC carry
their own CA files. A CA file the user's environment already names stays.

The App Store build's own hook (packaging/appstore/rthook_app_store.py) runs after this
one and always sets certifi's file: the App Sandbox can't read other folders.
"""

import os

import certifi

os.environ.setdefault("SSL_CERT_FILE", certifi.where())
