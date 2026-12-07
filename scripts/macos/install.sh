#!/bin/zsh
# Instala el bot y el dashboard como servicios de macOS (launchd): arrancan al
# iniciar sesión y se reinician solos si se cierran.
#   ./scripts/macos/install.sh            instalar / reiniciar
#   ./scripts/macos/install.sh uninstall  quitar
set -e
DIR="$(cd "$(dirname "$0")/../.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
UID_NUM="$(id -u)"
mkdir -p "$AGENTS" "$DIR/data"

for name in bot dashboard; do
  launchctl bootout "gui/$UID_NUM/com.tradingbot.$name" 2>/dev/null || true
done
if [[ "$1" == "uninstall" ]]; then
  rm -f "$AGENTS/com.tradingbot.bot.plist" "$AGENTS/com.tradingbot.dashboard.plist"
  echo "Servicios quitados."; exit 0
fi

[[ -x "$DIR/.venv/bin/tradingbot-run" ]] || { echo "Primero instala el bot (GUIA.md, paso 1)."; exit 1; }
[[ -f "$DIR/.env" ]] || cp "$DIR/.env.example" "$DIR/.env"

for name in bot dashboard; do
  sed "s|__DIR__|$DIR|g" "$DIR/scripts/macos/com.tradingbot.$name.plist" > "$AGENTS/com.tradingbot.$name.plist"
  launchctl bootstrap "gui/$UID_NUM" "$AGENTS/com.tradingbot.$name.plist"
done
echo "Listo. Dashboard: http://localhost:8501  ·  Registro: $DIR/data/bot.log"
