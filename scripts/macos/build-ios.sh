#!/bin/zsh
# Compila la app "Bot BTC" y la instala en tu iPhone (conectado por cable o en la misma red).
#   ./scripts/macos/build-ios.sh <ID-del-iPhone> [EQUIPO]
# ID del iPhone:  xcrun devicectl list devices    ·   EQUIPO: tu Team ID de Apple
# Con cuenta gratuita de Apple la app caduca a los 7 días: vuelve a ejecutar este script.
set -e
DIR="$(cd "$(dirname "$0")/../.." && pwd)"
DEVICE="$1"; TEAM="${2:-$(defaults read com.apple.dt.Xcode IDEProvisioningTeamManagerLastSelectedTeamID 2>/dev/null)}"
[[ -n "$DEVICE" ]] || { echo "Uso: $0 <ID-del-iPhone> [EQUIPO]"; xcrun devicectl list devices; exit 1; }
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"

TOKEN="$(cd "$DIR" && .venv/bin/tradingbot-api --show-token)"
URLS=""
if command -v tailscale >/dev/null && TS_IP="$(tailscale ip -4 2>/dev/null | head -1)" && [[ -n "$TS_IP" ]]; then
  URLS="http://$TS_IP:8600,"
fi
URLS="${URLS}http://$(scutil --get LocalHostName).local:8600"
LAN_IP="$(ipconfig getifaddr en0 || ipconfig getifaddr en1 || true)"
[[ -n "$LAN_IP" ]] && URLS="$URLS,http://$LAN_IP:8600"

# Supabase (opcional): solo la URL y la clave pública; la secreta nunca va en la app
envval() { grep -E "^$1=" "$DIR/.env" | tail -1 | cut -d= -f2- | sed -E 's/[[:space:]]+#.*$//; s/^["'"'"']//; s/["'"'"']$//'; }
SB_URL="$(envval SUPABASE_URL)"; SB_ANON="$(envval SUPABASE_ANON_KEY)"

# Avisos push: solo si el perfil de Apple los incluye (GUIA.md paso 5d). BOT_IOS_PUSH=1 para activarlos.
EXTRA=()
[[ "${BOT_IOS_PUSH:-$(envval BOT_IOS_PUSH)}" == "1" ]] && EXTRA=(CODE_SIGN_ENTITLEMENTS=Sources/BotBTC.entitlements)

cd "$DIR/ios/BotBTC"
xcodegen --quiet
xcodebuild -project BotBTC.xcodeproj -scheme BotBTC -configuration Release \
  -destination "id=$DEVICE" -derivedDataPath build -allowProvisioningUpdates \
  DEVELOPMENT_TEAM="$TEAM" BOT_API_URLS="$URLS" BOT_API_TOKEN="$TOKEN" \
  SUPABASE_URL="$SB_URL" SUPABASE_ANON_KEY="$SB_ANON" "${EXTRA[@]}" -quiet build
APP="$(ls -d build/Build/Products/Release-iphoneos/*.app | head -1)"
xcrun devicectl device install app --device "$DEVICE" "$APP"
echo "Instalada. Direcciones: $URLS"
[[ -n "$SB_URL" ]] && echo "Supabase: $SB_URL (inicia sesión en la app)" || true
echo "Si el iPhone dice 'Desarrollador no confiable': Ajustes → General → VPN y gestión de dispositivos → confiar."
