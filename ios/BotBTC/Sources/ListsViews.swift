import SwiftUI

struct TradesView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        NavigationStack {
            List {
                if model.trades.isEmpty {
                    Text("Todavía no hay operaciones. Con esta estrategia es normal: opera pocas veces al año.")
                        .foregroundStyle(.secondary)
                }
                ForEach(model.trades) { t in
                    HStack(alignment: .top, spacing: 12) {
                        Image(systemName: t.isBuy ? "arrow.down.circle.fill" : "arrow.up.circle.fill")
                            .font(.title2)
                            .foregroundStyle(t.isBuy ? .green : .red)
                        VStack(alignment: .leading, spacing: 2) {
                            HStack {
                                Text(t.isBuy ? "Compra" : "Venta").font(.headline)
                                Spacer()
                                Text(Fmt.usd(t.usd, decimals: 0)).font(.headline).monospacedDigit()
                            }
                            Text("\(Fmt.btc(t.qty)) a \(Fmt.usd(t.price, decimals: 0))")
                                .font(.subheadline).monospacedDigit()
                            Text("\(t.reasonText) · comisión \(Fmt.usd(t.fee))")
                                .font(.caption).foregroundStyle(.secondary)
                            Text(Fmt.date(t.date)).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    .padding(.vertical, 4)
                }
            }
            .refreshable { await model.refreshAll() }
            .navigationTitle("Operaciones")
        }
    }
}

struct EventsView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        NavigationStack {
            List {
                if model.events.isEmpty {
                    Text("Sin actividad todavía.").foregroundStyle(.secondary)
                }
                ForEach(model.events) { e in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(label(e.level)).font(.caption.bold())
                                .padding(.horizontal, 6).padding(.vertical, 2)
                                .background(color(e.level).opacity(0.15), in: Capsule())
                                .foregroundStyle(color(e.level))
                            Spacer()
                            Text(Fmt.date(e.date)).font(.caption).foregroundStyle(.secondary)
                        }
                        Text(e.message).font(.subheadline)
                    }
                    .padding(.vertical, 2)
                }
            }
            .refreshable { await model.refreshAll() }
            .navigationTitle("Actividad")
        }
    }

    private func label(_ level: String) -> String {
        ["operacion": "Operación", "riesgo": "Riesgo", "error": "Error", "app": "Desde la app"][level] ?? "Info"
    }

    private func color(_ level: String) -> Color {
        switch level {
        case "operacion": return .blue
        case "riesgo": return .orange
        case "error": return .red
        case "app": return .purple
        default: return .secondary
        }
    }
}
