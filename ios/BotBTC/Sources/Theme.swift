import Charts
import SwiftUI

// MARK: - Paleta

enum Palette {
    static let up = Color(red: 0.18, green: 0.80, blue: 0.47)
    static let down = Color(red: 0.98, green: 0.33, blue: 0.36)
    static let warn = Color(red: 1.00, green: 0.70, blue: 0.20)
    static let neutral = Color.secondary
    static let card = Color(.secondarySystemBackground)
    static let stroke = Color.primary.opacity(0.06)

    static func pnl(_ v: Double?) -> Color {
        guard let v else { return neutral }
        return v > 0.0001 ? up : v < -0.0001 ? down : neutral
    }

    static func risk(_ r: String) -> Color {
        switch r {
        case "bajo": return up
        case "medio": return .blue
        case "alto": return warn
        default: return down
        }
    }
}

// MARK: - Contenedores

struct Card<Content: View>: View {
    var padding: CGFloat = 16
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 8) { content }
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Palette.card, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Palette.stroke))
    }
}

struct SectionTitle: View {
    let title: String
    var trailing: String? = nil
    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            Text(title).font(.footnote.weight(.semibold)).textCase(.uppercase)
                .foregroundStyle(.secondary).tracking(0.6)
            Spacer()
            if let trailing { Text(trailing).font(.caption).foregroundStyle(.tertiary) }
        }
        .padding(.horizontal, 4)
    }
}

// MARK: - Piezas

struct Pill: View {
    let text: String
    var color: Color = .secondary
    var icon: String? = nil
    var filled = false
    var body: some View {
        HStack(spacing: 4) {
            if let icon { Image(systemName: icon).imageScale(.small) }
            Text(text)
        }
        .font(.caption2.weight(.bold)).textCase(.uppercase).tracking(0.4)
        .padding(.horizontal, 8).padding(.vertical, 4)
        .foregroundStyle(filled ? .white : color)
        .background(filled ? color : color.opacity(0.14), in: Capsule())
    }
}

struct ChangeLabel: View {
    let pct: Double?
    var decimals = 2
    var font: Font = .subheadline.weight(.semibold)
    var body: some View {
        let v = pct ?? 0
        HStack(spacing: 3) {
            Image(systemName: v > 0.0001 ? "arrow.up.right" : v < -0.0001 ? "arrow.down.right" : "minus")
                .imageScale(.small)
            Text(Fmt.pct(pct, decimals: decimals))
        }
        .font(font).monospacedDigit()
        .foregroundStyle(Palette.pnl(pct))
    }
}

struct Metric: View {
    let title: String, value: String
    var tint: Color? = nil
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            Text(value).font(.callout.weight(.semibold)).monospacedDigit()
                .foregroundStyle(tint ?? .primary).lineLimit(1).minimumScaleFactor(0.7)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Mini gráfico sin ejes, con degradado (verde si sube, rojo si baja).
struct Sparkline: View {
    let values: [Double]
    var height: CGFloat = 44
    var body: some View {
        let color = (values.last ?? 0) >= (values.first ?? 0) ? Palette.up : Palette.down
        let lo = values.min() ?? 0, hi = values.max() ?? 1
        let pad = max((hi - lo) * 0.15, hi * 0.0005)
        Chart(Array(values.enumerated()), id: \.offset) { i, v in
            AreaMark(x: .value("i", i), yStart: .value("min", lo - pad), yEnd: .value("v", v))
                .foregroundStyle(LinearGradient(colors: [color.opacity(0.28), color.opacity(0.0)],
                                                startPoint: .top, endPoint: .bottom))
                .interpolationMethod(.monotone)
            LineMark(x: .value("i", i), y: .value("v", v))
                .foregroundStyle(color)
                .lineStyle(StrokeStyle(lineWidth: 1.8, lineCap: .round))
                .interpolationMethod(.monotone)
        }
        .chartXAxis(.hidden).chartYAxis(.hidden)
        .chartYScale(domain: (lo - pad)...(hi + pad))
        .frame(height: height)
        .accessibilityHidden(true)
    }
}

/// Señal de tendencia de -1 (bajista) a +1 (alcista).
struct SignalMeter: View {
    let value: Double
    var body: some View {
        GeometryReader { geo in
            let w = geo.size.width
            ZStack(alignment: .leading) {
                Capsule().fill(Color.secondary.opacity(0.15))
                Rectangle().fill(Color.secondary.opacity(0.35)).frame(width: 1).offset(x: w / 2)
                let x = CGFloat((value + 1) / 2) * w
                Capsule()
                    .fill(value >= 0 ? Palette.up : Palette.down)
                    .frame(width: abs(x - w / 2), height: 6)
                    .offset(x: min(x, w / 2))
            }
        }
        .frame(height: 6)
        .accessibilityLabel("Señal \(Int(value * 100)) %")
    }
}

/// Barra de exposición: parte en largo (verde) y en corto (rojo) del capital.
struct ExposureBar: View {
    let long: Double, short: Double
    var body: some View {
        GeometryReader { geo in
            let w = geo.size.width
            let total = max(long + short, 1)
            HStack(spacing: 2) {
                if long > 0.005 { Capsule().fill(Palette.up).frame(width: w * long / total) }
                if short > 0.005 { Capsule().fill(Palette.down).frame(width: w * short / total) }
                if long + short < 1 { Capsule().fill(Color.secondary.opacity(0.2)) }
            }
        }
        .frame(height: 6)
    }
}

struct Banner: View {
    let icon: String, color: Color, title: String, text: String
    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon).foregroundStyle(color).font(.title3)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.subheadline.bold())
                Text(text).font(.footnote).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }
}

struct ErrorBanner: View {
    let text: String
    var body: some View {
        Banner(icon: "wifi.exclamationmark", color: Palette.down, title: "Sin conexión", text: text)
    }
}

struct Empty: View {
    let text: String
    var icon = "chart.line.uptrend.xyaxis"
    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: icon).font(.title2).foregroundStyle(.tertiary)
            Text(text).font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity, minHeight: 120)
        .padding(.horizontal)
    }
}

/// Punto de estado (verde/rojo) con texto: para la salud del sistema.
struct StatusDot: View {
    let ok: Bool
    let title: String
    let detail: String
    var body: some View {
        HStack(spacing: 10) {
            Circle().fill(ok ? Palette.up : Palette.down).frame(width: 8, height: 8)
                .shadow(color: (ok ? Palette.up : Palette.down).opacity(0.6), radius: 4)
            Text(title).font(.subheadline)
            Spacer()
            Text(detail).font(.footnote).foregroundStyle(.secondary).monospacedDigit()
        }
    }
}
