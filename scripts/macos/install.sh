#!/bin/zsh
# Instala el bot, el dashboard y la API de la app como servicios de macOS (launchd): arrancan al
# iniciar sesión y se reinician solos si se cierran.
#   ./scripts/macos/install.sh            instalar / reiniciar
#   ./scripts/macos/install.sh uninstall  quitar
set -e
DIR="$(cd "$(dirname "$0")/../.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
UID_NUM="$(id -u)"
mkdir -p "$AGENTS" "$DIR/data"

for name in bot dashboard api sync lab; do
  launchctl bootout "gui/$UID_NUM/com.tradingbot.$name" 2>/dev/null || true
done
if [[ "$1" == "uninstall" ]]; then
  rm -f "$AGENTS"/com.tradingbot.{bot,dashboard,api,sync,lab}.plist
  echo "Servicios quitados."; exit 0
fi

[[ -x "$DIR/.venv/bin/tradingbot-run" ]] || { echo "Primero instala el bot (GUIA.md, paso 1)."; exit 1; }
[[ -f "$DIR/.env" ]] || cp "$DIR/.env.example" "$DIR/.env"
# La clave de la app se crea antes de arrancar servicios (evita crearla dos veces)
(cd "$DIR" && "$DIR/.venv/bin/tradingbot-api" --show-token >/dev/null)

SERVICES=(bot dashboard api lab)
# Puente con Supabase solo si está configurado en .env (GUIA.md, paso 5c)
if grep -q '^SUPABASE_SERVICE_ROLE_KEY=.' "$DIR/.env"; then SERVICES+=(sync); else rm -f "$AGENTS/com.tradingbot.sync.plist"; fi
for name in $SERVICES; do
  sed "s|__DIR__|$DIR|g" "$DIR/scripts/macos/com.tradingbot.$name.plist" > "$AGENTS/com.tradingbot.$name.plist"
  launchctl bootstrap "gui/$UID_NUM" "$AGENTS/com.tradingbot.$name.plist"
done
echo "Laboratorio de estrategias en papel activo (registro: $DIR/data/lab.log)"
echo "Listo. Dashboard: http://localhost:8501  ·  API app: puerto 8600  ·  Registro: $DIR/data/bot.log"
if [[ " ${SERVICES[*]} " == *" sync "* ]]; then echo "Puente Supabase activo (registro: $DIR/data/sync.log)"; fi
