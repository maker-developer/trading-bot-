import SwiftUI

struct HomeView: View {
    @Environment(AppModel.self) private var model
    @State private var confirmReset = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let err = model.error { ErrorBanner(text: err) }
                    if let s = model.status {
                        banners(s)
                        capitalCard(s)
                        signalCard(s)
                        marketCard(s)
                        controls(s)
                    } else if model.loading {
                        ProgressView("Conectando con tu bot…").frame(maxWidth: .infinity).padding(.top, 80)
                    }
                    Text("Actualizado \(Fmt.ago(model.lastUpdate)) · se refresca cada 30 s")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                .padding()
            }
            .refreshable { await model.refreshAll() }
            .navigationTitle("Bot BTC")
            .toolbar {
                if let s = model.status {
                    ToolbarItem(placement: .topBarTrailing) {
                        Text(s.mode == "live" ? "REAL" : "PAPEL")
                            .font(.caption.bold())
                            .padding(.horizontal, 8).padding(.vertical, 3)
                            .background(s.mode == "live" ? Color.red : Color.secondary.opacity(0.2), in: Capsule())
                            .foregroundStyle(s.mode == "live" ? .white : .primary)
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

    @ViewBuilder private func banners(_ s: BotStatus) -> some View {
        if s.halted {
            Banner(icon: "octagon.fill", color: .red,
                   title: "Parado por caída máxima",
                   text: "Vendió todo y no operará hasta que lo reactives.")
        }
        if s.paused {
            Banner(icon: "pause.circle.fill", color: .orange, title: "En pausa",
                   text: "No abrirá posiciones nuevas. Las ventas y el stop siguen activos.")
        }
        if s.isStale {
            Banner(icon: "exclamationmark.triangle.fill", color: .yellow,
                   title: "El bot no responde",
                   text: "Última señal de vida \(Fmt.ago(s.lastStepDate)). Revisa la Mac mini.")
        }
    }

    private func capitalCard(_ s: BotStatus) -> some View {
        Card {
            Text("Capital").font(.subheadline).foregroundStyle(.secondary)
            Text(Fmt.usd(s.equity))
                .font(.system(size: 40, weight: .bold, design: .rounded))
                .monospacedDigit().minimumScaleFactor(0.6).lineLimit(1)
            HStack(spacing: 6) {
                Image(systemName: s.pnlPct >= 0 ? "arrow.up.right" : "arrow.down.right")
                Text("\(Fmt.pct(s.pnlPct, decimals: 2)) desde el inicio")
            }
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(s.pnlPct >= 0 ? .green : .red)
            Divider().padding(.vertical, 4)
            HStack {
                Metric(title: "Efectivo", value: Fmt.usd(s.cash, decimals: 0))
                Metric(title: "En BTC", value: Fmt.usd(s.btc * (s.price ?? 0), decimals: 0))
                Metric(title: "Caída desde máx.", value: Fmt.pct(s.drawdownPct))
            }
        }
    }

    private func signalCard(_ s: BotStatus) -> some View {
        Card {
            HStack(alignment: .firstTextBaseline) {
                Circle().fill(s.inPosition ? Color.green : Color.secondary).frame(width: 12, height: 12)
                Text(s.inPosition ? "Comprado" : "Fuera, en efectivo").font(.title3.bold())
                Spacer()
            }
            Text(s.inPosition
                 ? "El precio está por encima de su media: el bot mantiene BTC."
                 : "El precio está por debajo o cerca de su media: el bot espera en dólares.")
                .font(.subheadline).foregroundStyle(.secondary)
            if let p = s.priceVsSmaPct {
                BandGauge(value: p, band: s.bandPct).padding(.top, 6)
            }
            if s.inPosition, let entry = s.entryPrice {
                let stop = entry * (1 - (s.settings["stop_loss_pct"] ?? 0.15))
                Text("Compra a \(Fmt.usd(entry, decimals: 0)) · stop de emergencia \(Fmt.usd(stop, decimals: 0))")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
    }

    private func marketCard(_ s: BotStatus) -> some View {
        Card {
            Text("Mercado · \(s.symbol) en \(s.exchange.capitalized)").font(.subheadline).foregroundStyle(.secondary)
            HStack {
                Metric(title: "Precio", value: Fmt.usd(s.price, decimals: 0))
                Metric(title: "Media ~50 días", value: Fmt.usd(s.sma, decimals: 0))
                Metric(title: "Volatilidad", value: Fmt.pct(s.volAnnualPct, sign: false, decimals: 0))
            }
        }
    }

    private func controls(_ s: BotStatus) -> some View {
        VStack(spacing: 10) {
            Button {
                Task { await model.setPaused(!s.paused) }
            } label: {
                Label(s.paused ? "Reanudar compras" : "Pausar compras",
                      systemImage: s.paused ? "play.fill" : "pause.fill")
                    .frame(maxWidth: .infinity, minHeight: 44)
            }
            .buttonStyle(.borderedProminent)
            .sensoryFeedback(.success, trigger: s.paused)
            if s.halted {
                Button(role: .destructive) { confirmReset = true } label: {
                    Label("Reactivar tras la parada", systemImage: "arrow.counterclockwise")
                        .frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(.bordered)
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
        VStack(alignment: .leading, spacing: 4) {
            GeometryReader { geo in
                let w = geo.size.width
                let x = { (v: Double) in (v + range) / (2 * range) * w }
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.secondary.opacity(0.15)).frame(height: 8)
                    Rectangle().fill(Color.secondary.opacity(0.25))
                        .frame(width: x(band) - x(-band), height: 8).offset(x: x(-band))
                    Circle().fill(value > band ? Color.green : value < -band ? Color.accentColor : Color.orange)
                        .frame(width: 16, height: 16)
                        .offset(x: min(max(x(value) - 8, 0), w - 16))
                }
            }
            .frame(height: 16)
            HStack {
                Text("Vende < \(Fmt.pct(-band, decimals: 0))").font(.caption2)
                Spacer()
                Text("Precio \(Fmt.pct(value)) vs media").font(.caption.bold())
                Spacer()
                Text("Compra > \(Fmt.pct(band, decimals: 0))").font(.caption2)
            }
            .foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
    }
}

// MARK: - Piezas comunes

struct Card<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 6) { content }
            .padding()
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.background.secondary, in: RoundedRectangle(cornerRadius: 16))
    }
}

struct Metric: View {
    let title: String, value: String
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.callout.weight(.semibold)).monospacedDigit().lineLimit(1).minimumScaleFactor(0.7)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct Banner: View {
    let icon: String, color: Color, title: String, text: String
    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: icon).foregroundStyle(color).font(.title3)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.subheadline.bold())
                Text(text).font(.footnote).foregroundStyle(.secondary)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))
    }
}

struct ErrorBanner: View {
    let text: String
    var body: some View {
        Banner(icon: "wifi.exclamationmark", color: .red, title: "Sin conexión", text: text)
    }
}
