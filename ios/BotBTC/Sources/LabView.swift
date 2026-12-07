import Charts
import SwiftUI

/// Clasificación de las estrategias que corren en papel en la Mac mini.
struct LabView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    ReportCard()
                    if let lab = model.lab, lab.available {
                        header(lab)
                        ForEach(Array(lab.strategies.enumerated()), id: \.element.id) { i, s in
                            NavigationLink { LabDetailView(strategyID: s.id) } label: {
                                StrategyRow(rank: i + 1, s: s)
                            }
                            .buttonStyle(.plain)
                        }
                        if let sig = lab.signals, !sig.isEmpty { SignalsGrid(signals: sig) }
                        Text("Todo es simulación con precios reales de Kraken: ninguna de estas estrategias usa dinero. "
                             + "Sirven para ver en vivo cuál funciona mejor antes de decidir nada.")
                            .font(.caption).foregroundStyle(.secondary).padding(.horizontal, 4)
                    } else if model.lab != nil {
                        Card {
                            Empty(text: "El laboratorio aún no ha arrancado en la Mac mini. "
                                  + "Se activa al instalar los servicios (install.sh).", icon: "flask")
                        }
                    } else {
                        ProgressView().frame(maxWidth: .infinity).padding(.top, 80)
                    }
                }
                .padding()
            }
            .refreshable { await model.refreshAll() }
            .navigationTitle("Estrategias")
        }
    }

    private func header(_ lab: LabResponse) -> some View {
        Card {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Laboratorio en papel").font(.headline)
                    if let d = lab.benchDate {
                        Text("Desde \(Fmt.day(d)) · rebalanceo diario 00:00 UTC")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 2) {
                    Text("BTC en el periodo").font(.caption).foregroundStyle(.secondary)
                    ChangeLabel(pct: lab.btcSinceStartPct)
                }
            }
        }
    }
}

/// ¿Quién va ganando? Bot principal, laboratorio y BTC en el mismo periodo.
struct ReportCard: View {
    @Environment(AppModel.self) private var model
    private let periods = [(7, "7 días"), (30, "30 días"), (0, "Todo")]

    var body: some View {
        @Bindable var model = model
        Card {
            SectionTitle(title: "¿Quién va ganando?", trailing: "ganancia · peor caída")
            Picker("Periodo", selection: $model.reportDays) {
                ForEach(periods, id: \.0) { Text($0.1).tag($0.0) }
            }
            .pickerStyle(.segmented)
            if let r = model.reports[model.reportDays], !r.rows.isEmpty {
                Text(r.headline).font(.subheadline).fixedSize(horizontal: false, vertical: true)
                let worst = min(r.rows.map(\.maxDdPct).min() ?? -1, -1)
                VStack(spacing: 10) {
                    ForEach(r.rows) { row in ReportRowView(row: row, worstDrawdown: worst) }
                }
                .padding(.top, 4)
                Text("La barra muestra la peor caída dentro del periodo: cuanto más corta, más tranquila. "
                     + "Mantener BTC es la referencia a batir.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Empty(text: "El resumen aparece en cuanto haya unas horas de datos.", icon: "trophy")
            }
        }
    }
}

struct ReportRowView: View {
    let row: ReportRow
    let worstDrawdown: Double

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            Text(row.isReference ? "—" : "\(row.rank)")
                .font(.system(.subheadline, design: .rounded).weight(.bold)).monospacedDigit()
                .foregroundStyle(row.rank == 1 && !row.isReference ? AnyShapeStyle(.tint) : AnyShapeStyle(.secondary))
                .frame(width: 22, alignment: .leading)
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    Text(row.name).font(.subheadline.weight(row.kind == "bot" ? .bold : .regular)).lineLimit(1)
                    if row.isReference { Pill(text: "Referencia") }
                    if row.kind == "bot" { Pill(text: "Principal", color: .accentColor) }
                    if row.halted == true { Pill(text: "Parada", color: Palette.down, icon: "octagon.fill") }
                }
                GeometryReader { geo in
                    let f = min(max(row.maxDdPct / worstDrawdown, 0), 1)
                    ZStack(alignment: .leading) {
                        Capsule().fill(Color.secondary.opacity(0.12))
                        Capsule().fill(Palette.down.opacity(0.7)).frame(width: max(geo.size.width * f, f > 0 ? 3 : 0))
                    }
                }
                .frame(height: 5)
            }
            VStack(alignment: .trailing, spacing: 1) {
                ChangeLabel(pct: row.retPct, decimals: 1, font: .subheadline.weight(.semibold))
                Text(Fmt.pct(row.maxDdPct, decimals: 1)).font(.caption2).monospacedDigit().foregroundStyle(.secondary)
            }
            .frame(width: 86, alignment: .trailing)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(row.name): \(Fmt.pct(row.retPct, decimals: 1)), peor caída \(Fmt.pct(row.maxDdPct, decimals: 1))")
    }
}

struct StrategyRow: View {
    let rank: Int
    let s: LabStrategy

    var body: some View {
        Card {
            HStack(alignment: .top) {
                Text("\(rank)").font(.system(.title3, design: .rounded).weight(.bold))
                    .foregroundStyle(rank == 1 ? AnyShapeStyle(.tint) : AnyShapeStyle(.secondary))
                    .frame(width: 26, alignment: .leading)
                VStack(alignment: .leading, spacing: 4) {
                    Text(s.name).font(.headline).lineLimit(1)
                    HStack(spacing: 6) {
                        Pill(text: "Riesgo \(s.risk)", color: Palette.risk(s.risk))
                        if s.halted { Pill(text: "Parada", color: Palette.down, icon: "octagon.fill") }
                    }
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 2) {
                    Text(Fmt.usd(s.equity, decimals: 0)).font(.headline).monospacedDigit()
                    ChangeLabel(pct: s.pnlPct, font: .subheadline.weight(.semibold))
                }
            }
            if s.spark.count > 2 { Sparkline(values: s.spark, height: 40) }
            HStack(spacing: 14) {
                Metric(title: "24 h", value: Fmt.pct(s.changeDayPct, decimals: 2), tint: Palette.pnl(s.changeDayPct))
                Metric(title: "Caída máx.", value: Fmt.pct(s.drawdownPct))
                VStack(alignment: .leading, spacing: 4) {
                    Text("Exposición \(Int((s.longExposure + s.shortExposure) * 100)) %")
                        .font(.caption).foregroundStyle(.secondary)
                    ExposureBar(long: s.longExposure, short: s.shortExposure)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

/// Mapa de calor de la señal de tendencia de cada moneda.
struct SignalsGrid: View {
    let signals: [String: Double]
    private let cols = [GridItem(.adaptive(minimum: 92), spacing: 8)]

    var body: some View {
        Card {
            SectionTitle(title: "Tendencia por moneda", trailing: "−1 bajista · +1 alcista")
            LazyVGrid(columns: cols, spacing: 8) {
                ForEach(signals.sorted { $0.value > $1.value }, id: \.key) { sym, v in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(sym.components(separatedBy: "/").first ?? sym).font(.subheadline.weight(.semibold))
                        Text(String(format: "%+.2f", v)).font(.caption).monospacedDigit()
                        SignalMeter(value: v)
                    }
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background((v >= 0 ? Palette.up : Palette.down).opacity(0.08 + abs(v) * 0.14),
                                in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                }
            }
        }
    }
}

// MARK: - Detalle

struct LabDetailView: View {
    @Environment(AppModel.self) private var model
    let strategyID: String

    var body: some View {
        let s = model.labDetails[strategyID] ?? model.lab?.strategies.first { $0.id == strategyID }
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                if let s {
                    summary(s)
                    chart(s)
                    Card {
                        SectionTitle(title: "Cómo funciona")
                        Text(s.summary).font(.subheadline)
                        ForEach(s.sleeves) { sl in
                            HStack {
                                Text("\(Int(sl.weight * 100)) %").font(.subheadline.weight(.semibold)).monospacedDigit()
                                    .frame(width: 44, alignment: .leading)
                                Text(sl.name).font(.subheadline)
                                Spacer()
                                Pill(text: sl.venue == "perp" ? "Perpetuos" : "Spot",
                                     color: sl.venue == "perp" ? .purple : .blue)
                                if !sl.longOnly { Pill(text: "Cortos", color: Palette.down) }
                                if sl.maxGross > 1 { Pill(text: String(format: "×%.1f", sl.maxGross), color: Palette.warn) }
                            }
                        }
                    }
                    positions(s)
                    fills(s)
                } else {
                    ProgressView().frame(maxWidth: .infinity).padding(.top, 80)
                }
            }
            .padding()
        }
        .navigationTitle(s?.name ?? "Estrategia")
        .navigationBarTitleDisplayMode(.inline)
        .task { await model.loadLabDetail(strategyID) }
        .refreshable { await model.loadLabDetail(strategyID) }
    }

    private func summary(_ s: LabStrategy) -> some View {
        Card(padding: 18) {
            HStack {
                Pill(text: "Riesgo \(s.risk)", color: Palette.risk(s.risk))
                if s.halted { Pill(text: "Parada", color: Palette.down, icon: "octagon.fill") }
                Spacer()
                if let d = s.startedDate { Text("Desde \(Fmt.day(d))").font(.caption).foregroundStyle(.secondary) }
            }
            Text(Fmt.usd(s.equity))
                .font(.system(size: 36, weight: .bold, design: .rounded)).monospacedDigit()
            ChangeLabel(pct: s.pnlPct)
            Divider()
            HStack {
                Metric(title: "24 h", value: Fmt.pct(s.changeDayPct, decimals: 2), tint: Palette.pnl(s.changeDayPct))
                Metric(title: "Caída desde máx.", value: Fmt.pct(s.drawdownPct))
                Metric(title: "Bruta", value: String(format: "%.0f %%", s.gross * 100))
                Metric(title: "Neta", value: String(format: "%+.0f %%", s.net * 100), tint: Palette.pnl(s.net))
            }
        }
    }

    @ViewBuilder private func chart(_ s: LabStrategy) -> some View {
        Card {
            SectionTitle(title: "Estrategia vs. mantener BTC", trailing: "base 100")
            if let pts = s.equityPoints, pts.count > 1 {
                Chart {
                    ForEach(pts) { p in
                        if let b = p.btcIdx {
                            LineMark(x: .value("Fecha", p.date), y: .value("Índice", b), series: .value("S", "BTC"))
                                .foregroundStyle(by: .value("S", "BTC"))
                                .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                        }
                        LineMark(x: .value("Fecha", p.date), y: .value("Índice", p.idx), series: .value("S", "Estrategia"))
                            .foregroundStyle(by: .value("S", "Estrategia"))
                            .lineStyle(StrokeStyle(lineWidth: 2.2))
                    }
                }
                .chartForegroundStyleScale(["Estrategia": Color.accentColor, "BTC": Color.gray])
                .chartYScale(domain: .automatic(includesZero: false))
                .frame(height: 220)
            } else {
                Empty(text: "La curva aparece tras unas horas de funcionamiento.")
            }
        }
    }

    @ViewBuilder private func positions(_ s: LabStrategy) -> some View {
        Card {
            SectionTitle(title: "Posiciones", trailing: "\(s.positions.count)")
            if s.positions.isEmpty {
                Text("Sin posiciones: todo en efectivo, esperando tendencia.")
                    .font(.subheadline).foregroundStyle(.secondary)
            }
            ForEach(s.positions) { p in
                HStack(spacing: 10) {
                    Text(p.coin).font(.subheadline.weight(.semibold)).frame(width: 52, alignment: .leading)
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(p.weight >= 0 ? "Largo" : "Corto").font(.caption.weight(.semibold))
                                .foregroundStyle(p.weight >= 0 ? Palette.up : Palette.down)
                            Text(p.venue == "perp" ? "perpetuo" : "spot").font(.caption).foregroundStyle(.secondary)
                        }
                        if let sig = p.signal { SignalMeter(value: sig) }
                    }
                    Spacer()
                    VStack(alignment: .trailing, spacing: 2) {
                        Text(Fmt.usd(abs(p.value), decimals: 0)).font(.subheadline).monospacedDigit()
                        Text(String(format: "%+.1f %%", p.weight * 100)).font(.caption).monospacedDigit()
                            .foregroundStyle(.secondary)
                    }
                }
                .padding(.vertical, 2)
            }
        }
    }

    @ViewBuilder private func fills(_ s: LabStrategy) -> some View {
        if let f = s.fills, !f.isEmpty {
            Card {
                SectionTitle(title: "Últimas operaciones")
                ForEach(f.prefix(25)) { x in
                    HStack {
                        Image(systemName: x.side == "buy" ? "arrow.down.left.circle.fill" : "arrow.up.right.circle.fill")
                            .foregroundStyle(x.side == "buy" ? Palette.up : Palette.down)
                        VStack(alignment: .leading, spacing: 1) {
                            Text("\(x.side == "buy" ? "Compra" : "Venta") \(x.coin)").font(.subheadline)
                            Text("\(Fmt.date(x.date)) · \(x.reason)").font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text(Fmt.usd(x.usd, decimals: 0)).font(.subheadline).monospacedDigit()
                    }
                }
            }
        }
    }
}
