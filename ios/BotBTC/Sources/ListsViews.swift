import SwiftUI

/// Operaciones y registro de actividad del bot principal en una sola pestaña.
struct ActivityView: View {
    @Environment(AppModel.self) private var model
    @State private var section = 0

    var body: some View {
        NavigationStack {
            List {
                Picker("Sección", selection: $section) {
                    Text("Operaciones").tag(0)
                    Text("Actividad").tag(1)
                }
                .pickerStyle(.segmented)
                .listRowBackground(Color.clear)
                .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0))

                if section == 0 { trades } else { events }
            }
            .listStyle(.insetGrouped)
            .refreshable { await model.refreshAll() }
            .navigationTitle(section == 0 ? "Operaciones" : "Actividad")
            .sensoryFeedback(.selection, trigger: section)
        }
    }

    @ViewBuilder private var trades: some View {
        if model.trades.isEmpty {
            Text("Todavía no hay operaciones. Con esta estrategia es normal: opera pocas veces al año.")
                .foregroundStyle(.secondary)
        }
        ForEach(model.trades) { t in
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: t.isBuy ? "arrow.down.left.circle.fill" : "arrow.up.right.circle.fill")
                    .font(.title2)
                    .foregroundStyle(t.isBuy ? Palette.up : Palette.down)
                VStack(alignment: .leading, spacing: 3) {
                    HStack {
                        Text(t.isBuy ? "Compra" : "Venta").font(.headline)
                        Spacer()
                        Text(Fmt.usd(t.usd, decimals: 0)).font(.headline).monospacedDigit()
                    }
                    Text("\(Fmt.btc(t.qty)) a \(Fmt.usd(t.price, decimals: 0))")
                        .font(.subheadline).monospacedDigit()
                    HStack {
                        Text(t.reasonText)
                        Spacer()
                        Text("comisión \(Fmt.usd(t.fee))")
                    }
                    .font(.caption).foregroundStyle(.secondary)
                    Text(Fmt.date(t.date)).font(.caption).foregroundStyle(.tertiary)
                }
            }
            .padding(.vertical, 4)
        }
    }

    @ViewBuilder private var events: some View {
        if model.events.isEmpty {
            Text("Sin actividad todavía.").foregroundStyle(.secondary)
        }
        ForEach(model.events) { e in
            VStack(alignment: .leading, spacing: 5) {
                HStack {
                    Pill(text: label(e.level), color: color(e.level))
                    Spacer()
                    Text(Fmt.date(e.date)).font(.caption).foregroundStyle(.secondary)
                }
                Text(e.message).font(.subheadline)
            }
            .padding(.vertical, 2)
        }
    }

    private func label(_ level: String) -> String {
        ["operacion": "Operación", "riesgo": "Riesgo", "error": "Error", "app": "Desde la app"][level] ?? "Info"
    }

    private func color(_ level: String) -> Color {
        switch level {
        case "operacion": return .blue
        case "riesgo": return Palette.warn
        case "error": return Palette.down
        case "app": return .purple
        default: return .secondary
        }
    }
}
