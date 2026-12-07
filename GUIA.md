# Guía paso a paso

Esta guía es para usar el bot sin saber programar. Ve en orden: no saltes al
dinero real (paso 6) sin haber pasado por los anteriores.

**Resumen del bot:** opera solo BTC/USD en Kraken, sin apalancamiento. Compra
cuando el precio está claramente por encima de su media de unos 50 días y vende
cuando cae por debajo. Hace pocas operaciones al año. El porqué está en
[research/INFORME.md](research/INFORME.md).

---

## Paso 1. Preparar tu computadora (una sola vez)

En Mac:

1. Instala Python 3.12 desde https://www.python.org/downloads/ (botón amarillo).
2. Abre la app **Terminal** (Cmd + espacio, escribe "Terminal").
3. Descarga el proyecto. Si tienes `git`:
   ```bash
   git clone https://github.com/maker-developer/trading-bot-.git
   cd trading-bot-
   ```
   Si no, en GitHub pulsa **Code → Download ZIP**, descomprímelo y en Terminal
   escribe `cd ` (con espacio), arrastra la carpeta a la ventana y pulsa Enter.
4. Instala el bot:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e ".[exchange,dashboard,dev]"
   cp .env.example .env
   ```
5. Comprueba que todo está bien (debe decir "passed"):
   ```bash
   pytest -q
   ```

Cada vez que abras una Terminal nueva, entra en la carpeta y ejecuta
`source .venv/bin/activate` antes de usar los comandos.

---

## Paso 2. Ver la demo (5 minutos)

La demo pasa los últimos 2 años de BTC por el mismo motor del bot, para que
veas cómo se comporta sin esperar meses:

```bash
tradingbot-demo
BOT_DB_PATH=data/demo.sqlite streamlit run dashboard/app.py
```

Se abrirá el navegador con el dashboard. Para cerrarlo, pulsa Ctrl + C en la Terminal.

---

## Paso 3. Bot en modo papel (sin dinero, con precios reales)

```bash
tradingbot-run --once      # un ciclo de prueba: muestra precio, señal y capital
tradingbot-run             # se queda funcionando (Ctrl + C para parar)
```

En otra Terminal (con `source .venv/bin/activate`) abre el dashboard:

```bash
streamlit run dashboard/app.py
```

En la computadora solo funciona mientras esté encendida. Para 24/7 usa el paso 5a (Mac) o 5b (servidor).

**Es normal que pase días o semanas sin operar.** La estrategia espera
tendencias claras.

---

## Paso 4. Alertas en tu teléfono con Telegram (opcional, recomendado)

1. En Telegram busca **@BotFather**, envía `/newbot` y sigue las instrucciones.
   Al final te da un **token** (algo como `123456:ABC-...`).
2. Busca tu bot nuevo por su nombre y envíale "hola".
3. En el navegador abre `https://api.telegram.org/bot<TOKEN>/getUpdates`
   (cambia `<TOKEN>` por el tuyo) y copia el número que aparece en `"chat":{"id":`.
4. En el archivo `.env` rellena:
   ```
   TELEGRAM_BOT_TOKEN=tu-token
   TELEGRAM_CHAT_ID=tu-numero
   ```
5. Reinicia el bot. Recibirás un aviso al arrancar, en cada operación, en
   cada bloqueo de riesgo, si hay errores y un resumen cada mañana.

Comandos que puedes enviarle al bot: `/estado`, `/pausa` (no abre posiciones
nuevas; las ventas y stops siguen activos), `/reanudar`. Solo responde a tu chat.

---

## Paso 5a. Funcionar 24/7 en una Mac siempre encendida (por ejemplo, una Mac mini)

1. En **Configuración del Sistema → Energía**, activa "Evitar que entre en reposo
   automáticamente" y "Arrancar automáticamente tras un corte de energía".
2. Con el bot instalado (paso 1), ejecuta una vez:
   ```bash
   ./scripts/macos/install.sh
   ```
   El bot y el dashboard quedan como servicios: arrancan solos al iniciar la Mac
   y se reinician si se cierran. Dashboard: http://localhost:8501
3. Para quitarlos: `./scripts/macos/install.sh uninstall`. Tras cambiar `.env`,
   vuelve a ejecutar `./scripts/macos/install.sh` para reiniciarlos.

Si se va el internet o la luz, el bot se recupera solo al volver.

## Paso 5b. Funcionar 24/7 en un servidor (VPS)

Un VPS es una computadora en la nube siempre encendida. Recomendado:
**DigitalOcean**, Droplet de 1 GB (unos 6 USD al mes), región Nueva York o
Atlanta, con **Ubuntu 24.04**. (Hetzner subió mucho sus precios en EE. UU. en 2026.)

En el servidor (conectado por SSH):

```bash
curl -fsSL https://get.docker.com | sh
git clone https://github.com/maker-developer/trading-bot-.git
cd trading-bot-
cp .env.example .env
nano .env                  # edita (Ctrl + O para guardar, Ctrl + X para salir)
docker compose up -d --build
```

Se reinicia solo si el servidor se reinicia o si el bot falla.

- Ver qué hace: `docker compose logs -f bot`
- Parar: `docker compose down`
- Actualizar a una versión nueva: `git pull && docker compose up -d --build`
- Comandos del bot: `docker compose exec bot tradingbot-run --status`

**Dashboard desde tu computadora** (por seguridad solo escucha dentro del servidor):

```bash
ssh -L 8501:localhost:8501 usuario@IP-del-servidor
```

y abre http://localhost:8501 en tu navegador.

**Monitoreo (opcional):** si el bot deja de funcionar, el resumen diario de
Telegram no llega y el dashboard muestra un aviso de "sin señales de vida".

---

## Paso 5c. Usar la app fuera de casa (Supabase)

En casa la app habla directo con la Mac mini. Fuera de casa usa Supabase como buzón: la Mac
sube cada 30 s una copia de lo que ves en la app y recoge las órdenes que dejes (pausar,
reanudar, ajustes). La Mac no abre ningún puerto a internet.

1. En [supabase.com](https://supabase.com) crea un proyecto nuevo, por ejemplo `bot-btc`,
   región *East US*.
2. **SQL Editor** → pega el contenido de `supabase/migrations/0001_bot.sql` → **Run**.
3. **Authentication → Sign In / Providers** → desactiva *Allow new users to sign up*
   (así nadie más puede crearse una cuenta).
4. **Project Settings → API Keys**: copia la URL del proyecto, la clave *publishable* (o *anon*)
   y la *secret* (o *service_role*). Pégalas en el `.env` de la Mac (nunca en un chat):
   ```
   SUPABASE_URL=https://xxxx.supabase.co
   SUPABASE_ANON_KEY=sb_publishable_...
   SUPABASE_SERVICE_ROLE_KEY=sb_secret_...
   SUPABASE_OWNER_EMAIL=tu@correo.com
   ```
5. En la Mac, dentro de la carpeta del bot:
   ```bash
   .venv/bin/pip install -e ".[exchange,dashboard,api,push]"
   .venv/bin/tradingbot-sync --create-user   # te pide una contraseña para la app
   .venv/bin/tradingbot-sync --once          # prueba: debe decir "Sincronizado"
   ./scripts/macos/install.sh                # añade el servicio com.tradingbot.sync
   ./scripts/macos/build-ios.sh <ID-del-iPhone>
   ```
6. En la app: **Ajustes → Cambiar conexión → Por internet** → tu correo y contraseña.

La app elige sola: si estás en el Wi-Fi de casa va directo a la Mac (instantáneo); si no, por
Supabase (los datos tienen hasta 30 s de retraso y una orden tarda unos segundos en aplicarse).
Las órdenes que la Mac no recoja en 10 minutos caducan solas. Registro del puente:
`data/sync.log`.

Qué puede y qué no puede hacer alguien con tu contraseña de la app: lo mismo que la app
(pausar, reanudar, cambiar el riesgo dentro de los límites). Nunca pasar a dinero real, ver tus
claves de Kraken ni mover fondos: eso no existe en Supabase.

## Paso 5d. Avisos push al iPhone (opcional, recomendado)

La Mac te avisa en el iPhone de cada operación, de las paradas y si el bot o el laboratorio
dejan de responder (el "vigilante" revisa cada minuto), y los lunes manda el resumen
"¿quién va ganando?". **Requiere la cuenta de pago de Apple Developer (99 $/año)**: con la
gratuita Apple no permite avisos push, y la app se instala sin ellos (el resumen y las
alertas siguen en las pestañas Estrategias y Actividad). Necesita una clave de Apple que solo
tú puedes crear:

1. [developer.apple.com](https://developer.apple.com/account/resources/authkeys/list) →
   **Keys** → **+** → nombre `Bot BTC push` → marca **Apple Push Notifications service (APNs)**
   → **Continue** → **Register** → **Download**. Se descarga `AuthKey_XXXXXXXXXX.p8`
   (solo se puede descargar una vez: guárdala).
2. Apunta el **Key ID** (10 caracteres, aparece en la misma página) y tu **Team ID**
   (arriba a la derecha, en *Membership*).
3. En la Mac, dentro de la carpeta del bot:
   ```bash
   mkdir -p secrets && mv ~/Downloads/AuthKey_*.p8 secrets/AuthKey.p8 && chmod 600 secrets/AuthKey.p8
   ```
4. Añade al `.env` de la Mac (nunca en un chat ni en Git):
   ```
   BOT_APNS_KEY_FILE=secrets/AuthKey.p8
   BOT_APNS_KEY_ID=XXXXXXXXXX
   BOT_APNS_TEAM_ID=YYYYYYYYYY
   ```
5. `./scripts/macos/install.sh` para reiniciar los servicios, reinstala la app con los avisos
   activados (`BOT_PUSH=1 ./scripts/macos/build-ios.sh <ID-del-iPhone>`) y, en la app,
   **Ajustes → Avisos → Activar avisos**. En *Panel → Estado del sistema* debe aparecer
   "Avisos al iPhone: 1 iPhone".

## Paso 5e. Laboratorio de estrategias (en papel)

`install.sh` instala también `com.tradingbot.lab`: seis estrategias de la investigación v2
(`research/INFORME_V2.md`) corriendo a la vez **en papel**, con precios reales de Kraken y
10 000 USD simulados cada una. No tiene modo de dinero real. En la app, pestaña
**Estrategias**, ves la clasificación, la curva de cada una frente a BTC, sus posiciones y
operaciones. Déjalo correr 1-3 meses antes de sacar conclusiones.

```bash
.venv/bin/tradingbot-lab --status     # clasificación en la terminal
.venv/bin/tradingbot-lab --once       # un paso manual (prueba)
.venv/bin/tradingbot-lab --reset      # empezar el laboratorio de cero
```
Registro: `data/lab.log`.

## Paso 6. Dinero real (solo tras 1-3 meses en papel)

Pasa a este paso solo si:

- [ ] El bot lleva semanas en papel sin errores.
- [ ] Entiendes por qué compró y vendió cada vez.
- [ ] Vas a usar dinero que puedes perder entero.

1. Crea una cuenta en **Kraken** (kraken.com), verifica tu identidad y deposita USD.
2. Ve a **Settings → API → Create API key** y marca SOLO:
   - Query Funds
   - Query Open Orders & Trades
   - Query Closed Orders & Trades
   - Create & Modify Orders
   - Cancel/Close Orders

   **NO marques "Withdraw Funds"** ni nada de transferencias. Así, aunque
   alguien robara la clave, no podría sacar tu dinero.
3. En la misma pantalla restringe la clave a la **IP de tu servidor**.
4. En `.env` del servidor:
   ```
   BOT_MODE=live
   EXCHANGE_API_KEY=...
   EXCHANGE_API_SECRET=...
   BOT_MAX_LIVE_CAPITAL=500     # empieza con poco: el bot nunca usará más que esto
   BOT_LIVE_CONFIRM=si-dinero-real
   ```
5. Borra la simulación anterior para que el dashboard no mezcle datos:
   `mv data/bot.sqlite data/bot-papel.sqlite` (y los archivos `-wal` y `-shm`).
6. `docker compose up -d --build`. El aviso de Telegram dirá `[REAL]`.

El bot intenta primero órdenes límite (comisión maker, 0,40 %) y, si no se
llenan en unos minutos, completa a mercado (taker, 0,80 %). Los stops de
emergencia van directos a mercado.

---

## Comandos útiles

| Comando | Qué hace |
|---|---|
| `tradingbot-run --status` | Estado guardado: precio, señal, capital |
| `tradingbot-run --pause` / `--resume` | Pausar o reanudar compras nuevas |
| `tradingbot-run --reset-halt` | Reactivar tras una parada por caída máxima |
| `tradingbot-run --reset-paper` | Borrar la simulación y empezar de cero |
| `tradingbot-backtest --csv data/BTCUSDT_1h.csv --strategy sma_trend` | Backtest |
| `tradingbot-live --exchange kraken` | Monitor de mercado en tiempo real |

## Protecciones automáticas

| Protección | Valor | Qué pasa |
|---|---|---|
| Stop de emergencia | 15 % | Vende si BTC cae 15 % desde la compra |
| Pérdida diaria | 10 % | No compra más ese día |
| Órdenes por día | 4 | No abre más posiciones ese día |
| Caída máxima | 50 % | Vende todo y se detiene hasta que tú lo reactives |
| Volatilidad | 50 % anual | Compra menos cuando BTC está muy agitado |
| Tope de capital (real) | el que elijas | Nunca usa más que esa cantidad |

Todo se cambia en `.env`.

## Qué esperar

- No hay ganancias garantizadas. En 2023-2026, simplemente mantener BTC ganó
  más que el bot; el bot perdió menos en las caídas. Detalle en el informe.
- Caídas del 30-40 % del capital del bot son posibles.
- Guarda el historial (está en `data/bot.sqlite`, tabla de operaciones en el
  dashboard) para tus impuestos: cada venta de cripto es un evento imponible.
