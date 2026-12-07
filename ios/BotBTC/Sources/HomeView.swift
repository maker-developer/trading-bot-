import SwiftUI

struct HomeView: View {
    @Environment(AppModel.self) private var model
    @State private var confirmReset = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if let err = model.error { ErrorBanner(text: err) }
                    if let s = model.status {
                        banners(s)
                        hero(s)
                        positionCard(s)
                        labTeaser
                        marketCard(s)
                        healthCard(s)
                        controls(s)
                    } else if model.loading {
                        ProgressView("Conectando con tu bot…").frame(maxWidth: .infinity).padding(.top, 80)
                    }
                    Text("Actualizado \(Fmt.ago(model.lastUpdate)) · cada 30 s · vía \(model.connectedVia)")
                        .font(.caption).foregroundStyle(.tertiary)
                        .frame(maxWidth: .infinity)
                }
                .padding()
            }
            .background(Color(.systemBackground))
            .refreshable { await model.refreshAll() }
            .navigationTitle("Bot BTC")
            .toolbar {
                if let s = model.status {
                    ToolbarItem(placement: .topBarTrailing) {
                        Pill(text: s.mode == "live" ? "Real" : "Papel",
                             color: s.mode == "live" ? Palette.down : .secondary,
                             icon: s.mode == "live" ? "dollarsign.circle.fill" : "doc.text",
                             filled: s.mode == "live")
                    }
                }
            }
            .confirmationDialog("¿Reactivar el bot?", isPresented: $confirmReset, titleVisibility: .visible) {
                Button("Reactivar", role: .destructive) { Task { await model.resetHalt() } }
            } message: {
                Text("El bot se detuvo porque el capital cayó demasiado. Reactívalo solo si entiendes por qué pasó.")
            }
        }
    }

    // MARK: Avisos

    @ViewBuilder private func banners(_ s: BotStatus) -> some View {
        if s.halted {
            Banner(icon: "octagon.fill", color: Palette.down, title: "Parado por caída máxima",
                   text: "Vendió todo y no operará hasta que lo reactives.")
        }
        if s.paused {
            Banner(icon: "pause.circle.fill", color: Palette.warn, title: "En pausa",
                   text: "No abrirá posiciones nuevas. Las ventas y el stop siguen activos.")
        }
        if s.isStale {
            Banner(icon: "exclamationmark.triangle.fill", color: Palette.warn, title: "El bot no responde",
                   text: "Última señal de vida \(Fmt.ago(s.lastStepDate)). Revisa la Mac mini.")
        }
    }

    // MARK: Capital

    private func hero(_ s: BotStatus) -> some View {
        Card(padding: 18) {
            HStack {
                Text("Capital del bot principal").font(.subheadline).foregroundStyle(.secondary)
                Spacer()
                Text(s.symbol).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            }
            Text(Fmt.usd(s.equity))
                .font(.system(size: 42, weight: .bold, design: .rounded))
                .monospacedDigit().minimumScaleFactor(0.5).lineLimit(1)
                .contentTransition(.numericText(value: s.equity))
                .animation(.snappy, value: s.equity)
            HStack(spacing: 12) {
                ChangeLabel(pct: s.pnlPct)
                Text("desde el inicio").font(.subheadline).foregroundStyle(.secondary)
                Spacer()
                if let first = model.equity.first?.equity, let last = model.equity.last?.equity, first > 0 {
                    ChangeLabel(pct: (last / first - 1) * 100, font: .caption.weight(.semibold))
                    Text("\(model.equityDays) d").font(.caption).foregroundStyle(.secondary)
                }
            }
            if model.equity.count > 2 {
                Sparkline(values: model.equity.map(\.equity), height: 64).padding(.top, 4)
            }
            Divider().padding(.vertical, 2)
            HStack {
                Metric(title: "Efectivo", value: Fmt.usd(s.cash, decimals: 0))
                Metric(title: "En BTC", value: Fmt.usd(s.btc * (s.price ?? 0), decimals: 0))
                Metric(title: "Caída desde máx.", value: Fmt.pct(s.drawdownPct),
                       tint: s.drawdownPct < -10 ? Palette.down : nil)
            }
        }
    }

    // MARK: Posición

    private func positionCard(_ s: BotStatus) -> some View {
        Card {
            HStack(alignment: .center, spacing: 10) {
                Image(systemName: s.inPosition ? "arrow.up.forward.circle.fill" : "pause.circle.fill")
                    .font(.title2).foregroundStyle(s.inPosition ? Palette.up : .secondary)
                VStack(alignment: .leading, spacing: 1) {
                    Text(s.inPosition ? "Comprado" : "Fuera, en efectivo").font(.headline)
                    Text(s.inPosition ? "El precio supera su media de ~50 días: mantiene BTC."
                                      : "El precio está bajo o cerca de su media: espera en dólares.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            if let p = s.priceVsSmaPct {
                BandGauge(value: p, band: s.bandPct).padding(.top, 6)
            }
            if s.inPosition, let entry = s.entryPrice {
                let stop = entry * (1 - (s.settings["stop_loss_pct"] ?? 0.15))
                HStack {
                    Metric(title: "Precio de compra", value: Fmt.usd(entry, decimals: 0))
                    Metric(title: "Stop de emergencia", value: Fmt.usd(stop, decimals: 0), tint: Palette.down)
                    if let price = s.price {
                        Metric(title: "Resultado", value: Fmt.pct((price / entry - 1) * 100),
                               tint: Palette.pnl(price - entry))
                    }
                }
                .padding(.top, 4)
            }
        }
    }

    // MARK: Laboratorio (resumen)

    @ViewBuilder private var labTeaser: some View {
        if let lab = model.lab, lab.available, let best = lab.strategies.first {
            NavigationLink {
                LabDetailView(strategyID: best.id)
            } label: {
                Card {
                    HStack {
                        Label("Laboratorio", systemImage: "flask.fill").font(.subheadline.weight(.semibold))
                            .foregroundStyle(.tint)
                        Spacer()
                        Text("\(lab.strategies.count) estrategias en papel").font(.caption).foregroundStyle(.secondary)
                        Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary)
                    }
                    HStack(alignment: .center) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Va primera").font(.caption).foregroundStyle(.secondary)
                            Text(best.name).font(.headline).lineLimit(1)
                        }
                        Spacer()
                        ChangeLabel(pct: best.pnlPct, font: .headline)
                    }
                    if best.spark.count > 2 { Sparkline(values: best.spark, height: 36) }
                }
            }
            .buttonStyle(.plain)
        }
    }

    // MARK: Mercado

    private func marketCard(_ s: BotStatus) -> some View {
        Card {
            SectionTitle(title: "Mercado", trailing: "\(s.exchange.capitalized) · velas \(s.timeframe)")
            HStack {
                Metric(title: "Precio", value: Fmt.usd(s.price, decimals: 0))
                Metric(title: "Media ~50 d", value: Fmt.usd(s.sma, decimals: 0))
                Metric(title: "Volatilidad", value: Fmt.pct(s.volAnnualPct, sign: false, decimals: 0))
                Metric(title: "Horquilla", value: s.spreadBps.map { String(format: "%.1f pb", $0) } ?? "—")
            }
        }
    }

    // MARK: Salud

    private func healthCard(_ s: BotStatus) -> some View {
        Card {
            SectionTitle(title: "Estado del sistema")
            if let h = s.health {
                StatusDot(ok: h.botOk, title: "Bot principal", detail: Fmt.minutes(h.botAgeMin))
                StatusDot(ok: h.labOk, title: "Laboratorio", detail: Fmt.minutes(h.labAgeMin))
                StatusDot(ok: h.pushConfigured && h.pushDevices > 0, title: "Avisos al iPhone",
                          detail: h.pushConfigured ? "\(h.pushDevices) iPhone" : "falta configurar")
            } else {
                StatusDot(ok: !s.isStale, title: "Bot principal", detail: Fmt.ago(s.lastStepDate))
            }
            StatusDot(ok: model.error == nil, title: "Conexión", detail: model.connectedVia)
        }
    }

    // MARK: Controles

    private func controls(_ s: BotStatus) -> some View {
        VStack(spacing: 10) {
            Button {
                Task { await model.setPaused(!s.paused) }
            } label: {
                Label(s.paused ? "Reanudar compras" : "Pausar compras",
                      systemImage: s.paused ? "play.fill" : "pause.fill")
                    .font(.headline)
                    .frame(maxWidth: .infinity, minHeight: 48)
            }
            .buttonStyle(.borderedProminent)
            .buttonBorderShape(.roundedRectangle(radius: 14))
            .sensoryFeedback(.success, trigger: s.paused)
            if s.halted {
                Button(role: .destructive) { confirmReset = true } label: {
                    Label("Reactivar tras la parada", systemImage: "arrow.counterclockwise")
                        .frame(maxWidth: .infinity, minHeight: 48)
                }
                .buttonStyle(.bordered)
                .buttonBorderShape(.roundedRectangle(radius: 14))
            }
        }
    }
}

/// Dónde está el precio respecto a su media y a la banda de compra/venta.
struct BandGauge: View {
    let value: Double   // % sobre (o bajo) la media
    let band: Double    // ±% de la banda

    var body: some View {
        let range = max(abs(value) * 1.2, band * 4, 10)
        VStack(alignment: .leading, spacing: 6) {
            GeometryReader { geo in
                let w = geo.size.width
                let x = { (v: Double) in (v + range) / (2 * range) * w }
                ZStack(alignment: .leading) {
                    Capsule().fill(LinearGradient(colors: [Palette.down.opacity(0.35), Color.secondary.opacity(0.15),
                                                           Palette.up.opacity(0.35)],
                                                  startPoint: .leading, endPoint: .trailing))
                        .frame(height: 8)
                    Rectangle().fill(Color.secondary.opacity(0.35))
                        .frame(width: x(band) - x(-band), height: 8).offset(x: x(-band))
                    Circle().fill(value > band ? Palette.up : value < -band ? Palette.down : Palette.warn)
                        .overlay(Circle().strokeBorder(.background, lineWidth: 2))
                        .frame(width: 18, height: 18)
                        .offset(x: min(max(x(value) - 9, 0), w - 18))
                }
            }
            .frame(height: 18)
            HStack {
                Text("Vende < \(Fmt.pct(-band, decimals: 0))").font(.caption2)
                Spacer()
                Text("Precio \(Fmt.pct(value)) vs media").font(.caption.bold()).monospacedDigit()
                Spacer()
                Text("Compra > \(Fmt.pct(band, decimals: 0))").font(.caption2)
            }
            .foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
    }
}
