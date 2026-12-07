import Charts
import SwiftUI

struct ChartsView: View {
    @Environment(AppModel.self) private var model
    private let periods = [(7, "7 d"), (30, "30 d"), (90, "90 d"), (365, "1 año"), (3650, "Todo")]

    var body: some View {
        @Bindable var model = model
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Card {
                        SectionTitle(title: "Bot vs. mantener BTC", trailing: "base 100")
                        Picker("Periodo", selection: $model.equityDays) {
                            ForEach(periods, id: \.0) { Text($0.1).tag($0.0) }
                        }
                        .pickerStyle(.segmented)
                        if model.equity.count < 2 {
                            Empty(text: "Aún hay pocos datos. El bot guarda un punto cada 5 minutos.")
                        } else {
                            EquityChart(points: model.equity)
                        }
                    }
                    Card {
                        SectionTitle(title: "Precio, media y operaciones", trailing: "velas 4 h · ~60 d")
                        if model.chart.isEmpty {
                            Empty(text: "El gráfico aparece tras el primer ciclo del bot.")
                        } else {
                            PriceChart(points: model.chart, trades: model.trades)
                        }
                    }
                }
                .padding()
            }
            .refreshable { await model.refreshAll() }
            .navigationTitle("Gráficos")
        }
    }
}

struct EquityChart: View {
    let points: [EquityPoint]
    @State private var selected: Date?

    var body: some View {
        let sel = selected.flatMap { d in points.min { abs($0.date.timeIntervalSince(d)) < abs($1.date.timeIntervalSince(d)) } }
        Chart {
            ForEach(points) { p in
                LineMark(x: .value("Fecha", p.date), y: .value("Índice", p.holdIdx), series: .value("Serie", "Mantener BTC"))
                    .foregroundStyle(by: .value("Serie", "Mantener BTC"))
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                LineMark(x: .value("Fecha", p.date), y: .value("Índice", p.botIdx), series: .value("Serie", "Bot"))
                    .foregroundStyle(by: .value("Serie", "Bot"))
                    .lineStyle(StrokeStyle(lineWidth: 2.2))
            }
            if let sel {
                RuleMark(x: .value("Fecha", sel.date))
                    .foregroundStyle(.secondary.opacity(0.4))
                    .annotation(position: .top, overflowResolution: .init(x: .fit(to: .chart), y: .disabled)) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(Fmt.date(sel.date)).font(.caption2.bold())
                            Text("Bot \(sel.botIdx, specifier: "%.1f") · BTC \(sel.holdIdx, specifier: "%.1f")").font(.caption2)
                            Text(Fmt.usd(sel.equity, decimals: 0)).font(.caption2)
                        }
                        .padding(8).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    }
            }
        }
        .chartForegroundStyleScale(["Bot": Color.accentColor, "Mantener BTC": Color.gray])
        .chartXSelection(value: $selected)
        .chartYScale(domain: .automatic(includesZero: false))
        .frame(height: 240)
    }
}

struct PriceChart: View {
    let points: [ChartPoint]
    let trades: [Trade]

    var body: some View {
        let start = points.first?.date ?? .distantPast
        let visible = trades.filter { $0.date >= start }
        Chart {
            ForEach(points) { p in
                LineMark(x: .value("Fecha", p.date), y: .value("USD", p.close), series: .value("Serie", "Precio"))
                    .foregroundStyle(by: .value("Serie", "Precio"))
                if let sma = p.sma {
                    LineMark(x: .value("Fecha", p.date), y: .value("USD", sma), series: .value("Serie", "Media"))
                        .foregroundStyle(by: .value("Serie", "Media"))
                }
            }
            ForEach(visible) { t in
                PointMark(x: .value("Fecha", t.date), y: .value("USD", t.price))
                    .symbol(t.isBuy ? .triangle : .square)
                    .symbolSize(90)
                    .foregroundStyle(t.isBuy ? Palette.up : Palette.down)
            }
        }
        .chartForegroundStyleScale(["Precio": Color.accentColor, "Media": Palette.warn])
        .chartYScale(domain: .automatic(includesZero: false))
        .frame(height: 240)
        Text("▲ compra · ■ venta").font(.caption).foregroundStyle(.secondary)
    }
}
