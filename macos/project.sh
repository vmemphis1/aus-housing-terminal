# How the Aus Housing Terminal Mac app starts the web app. Read by macos/launcher.sh.
#
# The server runs from the project folder, like start.command, so real figures
# are read from and saved to ./private-data. While it runs it keeps checking
# for new releases, rents and vacancy rates.

APP_NAME="Aus Housing Terminal"
APP_ID="com.github.vmemphis1.aus-housing-terminal"
PORT=8050
APP_URL="http://localhost:8050/"
HEALTH_MATCH="Aus Housing Terminal"

# Settings from your Terminal that install-app.command copies into the app.
SAVE_VARS="AHT_DATA_DIR"

prepare() {
  # The same order as start.command: this folder's virtual environment, then
  # Python 3.14 from python.org, then any python3, then the pipx install.
  PY=""
  for candidate in .venv/bin/python /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 python3; do
    if "$candidate" -c 'import aht' >/dev/null 2>&1; then
      PY="$candidate"
      return 0
    fi
  done
  [ -x "$HOME/.local/bin/aht" ] && return 0
  fail "Couldn't find Aus Housing Terminal's Python setup. Follow the Install steps in the README, then open the app again."
}

serve() {
  if [ -n "$PY" ]; then
    exec "$PY" -m aht serve --port "$PORT"
  fi
  exec "$HOME/.local/bin/aht" serve --port "$PORT"
}

# On a Raspberry Pi, pi/install.sh runs this once to install the Python packages.
pi_setup() {
  # Use PyPI only. Raspberry Pi OS also points pip at piwheels, which can fail part way,
  # and every package this needs has a ready-made Pi build on PyPI.
  export PIP_CONFIG_FILE=/dev/null
  [ -x .venv/bin/python ] || python3 -m venv .venv || fail "Couldn't make a Python environment in .venv."
  .venv/bin/python -m pip --version >/dev/null 2>&1 || .venv/bin/python -m ensurepip >/dev/null || fail "Couldn't set up pip in .venv."
  .venv/bin/python -m pip install -q --disable-pip-version-check -e . || fail "Couldn't install Aus Housing Terminal's Python packages."
}
