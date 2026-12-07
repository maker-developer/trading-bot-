# Informe de investigación v2: votación, multimoneda, cortos y apalancamiento

Fecha: diciembre 2026. Código: `research/portfolio_research.py` (reproducible). Tablas
completas: `research/cartera_resultados.md`.

## Resumen en 6 líneas

1. **No existe un bot "1000 veces más poderoso".** Cualquier backtest que lo prometa está
   sobreajustado. Se probaron más de 40 variantes con costes reales y fuera de muestra.
2. Lo que **sí mejora** de forma robusta es el **riesgo**: la estrategia "Combinada" perdió
   como máximo un 26-33 % frente al 50 % del bot actual y al 77 % de mantener BTC.
3. A cambio **gana menos en los años muy alcistas** (2023-2024): fuera de muestra hizo
   21 % anual frente al 36 % del bot actual y al 50 % de mantener BTC.
4. **Cortos y multimoneda** brillaron en 2018-2022 y **fallaron en 2023-2026** (+1,8 % anual
   el largo/corto). Es la señal clásica de sobreajuste: no se recomiendan aún.
5. **Apalancamiento ×2-×3** multiplica las caídas más que las ganancias: ×3 llegó a -79 %
   y con costes altos perdió dinero.
6. Decisión: el bot principal **no cambia** (salvo robustez). Las 6 mejores ideas corren en
   un **laboratorio en papel** con precios reales para que los datos decidan en 1-3 meses.

## Método

- Datos diarios y de 4 h de Kraken/Binance, 2018-2026. BTC, ETH, SOL y un universo de 11
  monedas que **incluye monedas que murieron** (LUNA cortada el 13-may-2022, FTT el
  15-nov-2022) para no engañarnos con el sesgo de supervivencia.
- **Elección** con 2018-2022 (IS); **comprobación** con 2023-oct 2026 (OOS), sin tocar nada.
- Señal "votación": 21 votos (media móvil, momento y canal × 7 plazos de 20 a 250 días).
  Tamaño por volatilidad objetivo, límites por moneda y escalado por covarianza de cartera.
- Costes: Kraken spot 0,40 % (maker) / 0,80 % (taker); perpetuos 0,10 % por lado más
  financiación 0,01 % cada 8 h; escenario "caro" 0,25 % + 0,10 % de deslizamiento;
  préstamo en margen spot 44 % anual. Liquidación simulada dentro de cada vela.
- Remuestreo por bloques (1000 caminos) para ver el rango de resultados posibles.

## Estrategias del laboratorio (velas diarias, como funcionan en vivo)

| Estrategia | 2018-22 anual | 2018-22 caída máx. | 2023-26 anual | 2023-26 caída máx. | Peor año | Remuestreo: anual típico / caída típica |
|---|---:|---:|---:|---:|---:|---:|
| **Combinada** (recomendada) | 59 % | -26 % | 21 % | -33 % | -8 % | 42 % / -40 % |
| Tendencia BTC (votación) | 48 % | -27 % | 26 % | -36 % | -12 % | 40 % / -42 % |
| Multimoneda | 65 % | -31 % | 16 % | -39 % | -13 % | 43 % / -48 % |
| Largo/corto | 70 % | -35 % | 2 % | -43 % | -11 % | 35 % / -56 % |
| Combinada ×1,5 | 86 % | -34 % | 25 % | -49 % | -11 % | 57 % / -56 % |
| BTC ×2 (alto riesgo) | 58 % | -73 % | 65 % | -60 % | -64 % | 65 % / -73 % |
| *Bot actual (referencia)* | *61 %* | *-51 %* | *36 %* | *-41 %* | — | *51 % / -47 %* |
| *Mantener BTC (referencia)* | *24 %* | *-77 %* | *50 %* | *-53 %* | *-64 %* | *37 % / -75 %* |

"Combinada" = 50 % tendencia de BTC en spot + 50 % cartera largo/corto de 11 monedas en
perpetuos que solo se pone corta con señal claramente bajista (< -0,3). Se rebalancea una vez
al día y vuelve al 50/50 cada mes.

## Hallazgos importantes

- **Comisiones**: con órdenes "taker" en Kraken spot la votación pierde 6-12 puntos al año
  solo en comisiones. Usar órdenes limitadas (maker) o perpetuos es obligatorio.
- **Margen spot de Kraken** para cortos: el interés (≈44 % anual en la simulación) destruye la
  estrategia (-9 % anual OOS). Los cortos solo tienen sentido con perpetuos.
- **Regla de EE. UU.**: los perpetuos de cripto para residentes en EE. UU. tienen acceso
  limitado y cambiante. Por eso el laboratorio es solo papel y el modo real sigue bloqueado.
- **Sensibilidad**: los resultados no dependen de un parámetro mágico (plazos, banda y
  frecuencia cambian el resultado pocos puntos), lo cual es buena señal; pero ninguna variante
  arregla el mal 2023-2026 de los cortos.
- **Combinada ×1,5** gana un poco más que la Combinada pero cae bastante más: no compensa.

## Qué hacer con esto

1. Dejar el bot principal como está, en papel.
2. Mirar la pestaña **Estrategias** de la app durante 1-3 meses.
3. Si la Combinada se comporta como en la investigación (caídas bastante menores que BTC),
   valorar cambiar el bot principal a ella, **siempre en papel primero**.
4. Nada de dinero real hasta revisar juntos los resultados del laboratorio.

Rendimientos pasados no garantizan nada. Esto no es asesoramiento financiero.
