#!/bin/sh
# Double-click to start the housing terminal and open it in your browser.
cd "$(dirname "$0")" || exit 1
# Run from this folder so real figures are read from and saved to ./private-data.

URL=http://127.0.0.1:8050
# Already running? Just open it.
if curl -s -o /dev/null "$URL"; then open "$URL"; exit 0; fi

# python.org's Python ships without CA certificates, so HTTPS to Cotality fails;
# use the bundle built into macOS.
export SSL_CERT_FILE="${SSL_CERT_FILE:-/etc/ssl/cert.pem}"

# Prefer a Python with the editable install (runs this folder's code), else the pipx copy.
for PY in .venv/bin/python /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 python3; do
  if "$PY" -c 'import aht' 2>/dev/null; then exec "$PY" -m aht serve --open; fi
done
exec "$HOME/.local/bin/aht" serve --open
