import SwiftUI

@main
struct BotBTCApp: App {
    @State private var model = AppModel()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .tint(.accentColor)
        }
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.scenePhase) private var phase

    var body: some View {
        Group {
            if model.isConfigured {
                TabView {
                    HomeView().tabItem { Label("Inicio", systemImage: "house") }
                    ChartsView().tabItem { Label("Gráficos", systemImage: "chart.xyaxis.line") }
                    TradesView().tabItem { Label("Operaciones", systemImage: "arrow.left.arrow.right") }
                    EventsView().tabItem { Label("Actividad", systemImage: "list.bullet.rectangle") }
                    SettingsView().tabItem { Label("Ajustes", systemImage: "slider.horizontal.3") }
                }
            } else {
                NavigationStack { ConnectionView(firstRun: true) }
            }
        }
        // Se actualiza solo mientras la app está en primer plano
        .task(id: phase == .active && model.isConfigured) {
            if phase == .active && model.isConfigured { await model.autoRefresh() }
        }
    }
}

// MARK: - Formato

enum Fmt {
    static func usd(_ v: Double?, decimals: Int = 2) -> String {
        guard let v else { return "—" }
        return v.formatted(.currency(code: "USD").precision(.fractionLength(decimals)))
    }
    static func pct(_ v: Double?, sign: Bool = true, decimals: Int = 1) -> String {
        guard let v else { return "—" }
        let s = String(format: "%.\(decimals)f %%", v)
        return sign && v > 0 ? "+" + s : s
    }
    static func btc(_ v: Double) -> String { String(format: "%.6f BTC", v) }
    static func date(_ d: Date) -> String {
        d.formatted(.dateTime.day().month(.abbreviated).hour().minute())
    }
    static func ago(_ d: Date?) -> String {
        guard let d else { return "nunca" }
        return d.formatted(.relative(presentation: .named))
    }
}
