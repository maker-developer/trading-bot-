# Informe de investigación: qué estrategia usa el bot

Fecha: diciembre de 2026. Datos: BTC/USDT por hora, de agosto de 2017 a octubre
de 2026 (80 581 velas, archivo público de Binance). El precio de BTC en Kraken o
Coinbase es prácticamente el mismo, así que sirve para investigar.

## 1. Comisiones en EE. UU. (lo que más condiciona la estrategia)

| Exchange | Maker (orden límite) | Taker (orden a mercado) |
|---|---|---|
| Kraken Pro, nivel 1 (desde jul-2026) | 0,40 % | 0,80 % |
| Coinbase Advanced, nivel 1 (desde sep-2026, fuentes de terceros) | 0,50 % | 0,90 % |

Una ida y vuelta cuesta entre 0,8 % y 1,8 %. Con eso, cualquier estrategia que
opere varias veces al día pierde dinero. **Conclusión: pocas operaciones al año,
siguiendo tendencias largas, en Kraken.**

Fuentes: [Kraken, nuevas comisiones Pro](https://blog.kraken.com/product/pro/new-kraken-pro-fee-tiers),
[Kraken Pro fees](https://www.kraken.com/en-us/pro/fees),
[Coinbase Advanced fees](https://help.coinbase.com/en/coinbase/trading-and-funding/advanced-trade/advanced-trade-fees),
[PrimeXBT sobre Coinbase](https://primexbt.com/news/coinbase-cuts-advanced-platform-trading-fees-and-lowers-volume-threshold/).

## 2. Método

- Se probaron 4 familias: comprar y mantener, precio sobre su media (`sma_trend`),
  ruptura de canal (`donchian`) y cruce de medias (`sma_cross`), con velas de
  1 día y de 4 horas, 140 combinaciones de parámetros en total.
- Cada una con comisiones maker y taker de Kraken, más 0,05 % de slippage.
- Con y sin ajuste de tamaño por volatilidad (`vol50`: la posición se reduce
  cuando BTC se mueve más de un 50 % anualizado).
- **In-sample 2017-2022** para elegir. **Out-of-sample 2023-2026** solo para
  comprobar, sin volver a ajustar. Resultados completos en `resultados.md` y
  `resultados.csv` (se regeneran con `strategy_research.py`).

## 3. Resultados (comisiones taker, las peores)

| | 2017-2022 CAGR | 2017-2022 caída máx. | 2023-2026 CAGR | 2023-2026 caída máx. |
|---|---|---|---|---|
| Comprar y mantener BTC | 28 % | **-83 %** | **49 %** | -53 % |
| `sma_trend` 4h, media 300 velas (≈50 días), banda 2 %, vol50 | **51 %** | -59 % | 36 % | **-41 %** |
| Mediana de la familia `sma_trend` (vol50) | — | — | 25-29 % | -36 a -41 % |
| Mediana de `donchian` | — | — | 10-12 % | -39 a -44 % |

Lectura honesta:

- **En el periodo de elección** (que incluye dos mercados bajistas), seguir la
  tendencia casi duplicó el rendimiento y evitó lo peor de las caídas.
- **En el periodo de prueba** (2023-2026, casi todo alcista), comprar y
  mantener ganó más. La estrategia ganó menos, pero con caídas más pequeñas.
- El valor del bot es **proteger en los mercados bajistas**, no ganarle a BTC
  en un mercado alcista. Si BTC solo sube, el bot ganará menos que tenerlo.
- `donchian` fue la mejor en 2017-2022 y la peor después: un caso típico de
  sobreajuste. Por eso no se eligió.
- Un stop de emergencia del 15 % y un límite de pérdida diaria del 10 % casi no
  cambian el resultado. Se dejan como red de seguridad.

## 4. Configuración elegida (por defecto en el bot)

- Exchange: **Kraken**, par **BTC/USD**, velas de **4 horas**.
- Estrategia: `sma_trend(window=300, band=0.02)`. Comprado si el precio supera su
  media de ~50 días en un 2 %; vende si cae un 2 % por debajo. Unas 4-6
  operaciones al año.
- Tamaño: hasta el 100 % del capital asignado al bot, reducido por volatilidad
  (objetivo 50 % anual).
- Riesgo: stop de emergencia 15 %, pérdida diaria máxima 10 %, máximo 4 órdenes
  al día y parada total si el capital cae un 50 % desde su máximo.

Se eligió la zona de parámetros que funcionaba bien en general en 2017-2022
(medias de 50 a 100 días con banda), no el mejor punto aislado.

## 5. Qué esperar (sin adornos)

- Rendimientos pasados no garantizan nada. Caídas del 40 % siguen siendo
  posibles: arriesga solo dinero que puedas perder.
- Habrá rachas de varias operaciones perdedoras seguidas cuando el mercado va de
  lado; es el coste de esta estrategia.
- Para reducir las caídas, asigna al bot solo una parte de tu dinero.
- Antes de usar dinero real: al menos **1-3 meses en modo papel**.
