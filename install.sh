#!/bin/bash
# Installs or updates CoFounder for this Mac user.
#   ./install.sh            install or update
#   ./install.sh --remove   stop it and remove the command; keeps ~/.cofounder (its memory)
# It runs from ~/.cofounder because macOS keeps background jobs out of Desktop, Documents and Downloads.
set -euo pipefail
cd "$(dirname "$0")"
DATA="${HOME:?}/.cofounder"
BIN="${HOME:?}/.local/bin/cofounder"
AGENTS="${HOME:?}/Library/LaunchAgents"
APP="${HOME:?}/Applications/CoFounder.app"
WORKER="in.cofounder.worker"
WEB="in.cofounder.dashboard"

if [ -e "$BIN" ] && ! grep -q "cofounder/app" "$BIN"; then
  echo "$BIN belongs to something else. Nothing was changed." >&2; exit 1
fi
if [ -e "$APP" ] && [ ! -f "$APP/Contents/Resources/in.cofounder" ]; then
  echo "$APP belongs to something else. Nothing was changed." >&2; exit 1
fi
if [ -f "$AGENTS/in.gcmconventschool.upnotes-cofounder.plist" ]; then
  echo "The old UpNotes engine is still installed. Remove it first: ~/.upnotes-engine/source/install.sh --remove" >&2; exit 1
fi
if [ -f "$DATA/lock" ] && ! /usr/bin/python3 -c 'import fcntl,sys; fcntl.flock(open(sys.argv[1]), fcntl.LOCK_EX|fcntl.LOCK_NB)' "$DATA/lock" 2>/dev/null; then
  echo "CoFounder is working right now. Try again when it has finished (see: cofounder status)." >&2; exit 1
fi

for L in "$WORKER" "$WEB"; do launchctl bootout "gui/$UID/$L" 2>/dev/null || true; done
if [ "${1:-}" = "--remove" ]; then
  [ -f "$APP/Contents/Resources/in.cofounder" ] && rm -r "${HOME:?}/Applications/CoFounder.app"
  rm -f "${HOME:?}/Library/LaunchAgents/in.cofounder.worker.plist" "${HOME:?}/Library/LaunchAgents/in.cofounder.dashboard.plist" "${HOME:?}/.local/bin/cofounder"
  echo "Stopped. Its memory is still in $DATA"; exit 0
fi

mkdir -p "$DATA/logs" "$DATA/app/prompts" "$(dirname "$BIN")" "$AGENTS"
chmod 700 "$DATA"
cp app/*.py app/app.js app/style.css "$DATA/app/"
cp app/prompts/*.md "$DATA/app/prompts/"
printf '#!/bin/sh\nexec /usr/bin/python3 "%s/app/cofounder.py" "$@"\n' "$DATA" > "$BIN"
chmod +x "$BIN"

# The icon in ~/Applications: opens the dashboard, already signed in
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
touch "$APP/Contents/Resources/in.cofounder"
cp docs/CoFounder.icns "$APP/Contents/Resources/"
printf '#!/bin/sh\nexec "%s"\n' "$BIN" > "$APP/Contents/MacOS/CoFounder"
chmod +x "$APP/Contents/MacOS/CoFounder"
cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>in.cofounder.app</string>
  <key>CFBundleName</key><string>CoFounder</string>
  <key>CFBundleExecutable</key><string>CoFounder</string>
  <key>CFBundleIconFile</key><string>CoFounder</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSUIElement</key><true/>
</dict></plist>
EOF

agent() { # label, command, extra keys, log name
  cat > "$AGENTS/$1.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$1</string>
  <key>ProgramArguments</key><array><string>/usr/bin/python3</string><string>$DATA/app/cofounder.py</string><string>$2</string></array>
  $3
  <key>WorkingDirectory</key><string>$DATA</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
  <key>RunAtLoad</key><true/>
  <key>Umask</key><integer>63</integer>
  <key>StandardOutPath</key><string>$DATA/logs/$4.log</string>
  <key>StandardErrorPath</key><string>$DATA/logs/$4.log</string>
</dict></plist>
EOF
  plutil -lint -s "$AGENTS/$1.plist"
  # launchd needs a moment to let go of the old copy
  for _ in 1 2 3 4 5; do launchctl bootstrap "gui/$UID" "$AGENTS/$1.plist" 2>/dev/null && return 0; sleep 1; done
  echo "macOS did not accept $1" >&2; return 1
}
agent "$WORKER" wake "<key>StartInterval</key><integer>120</integer><key>ProcessType</key><string>Background</string>" worker
agent "$WEB" serve "<key>KeepAlive</key><true/>" dashboard
echo "Installed. Dashboard: http://127.0.0.1:4780 (or open CoFounder from Applications or Spotlight)"
