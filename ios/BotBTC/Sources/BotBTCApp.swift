import LocalAuthentication
import SwiftUI
import UserNotifications

/// Recibe de iOS el token de avisos push y muestra los avisos aunque la app esté abierta.
final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    weak var model: AppModel?

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    func application(_ application: UIApplication,
                     didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        Task { @MainActor in await model?.didRegister(token: deviceToken) }
    }

    func application(_ application: UIApplication,
                     didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Task { @MainActor in model?.didFailToRegister(error.localizedDescription) }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification)
        async -> UNNotificationPresentationOptions {
        [.banner, .sound, .list]
    }
}

@main
struct BotBTCApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @State private var model = AppModel()
    @AppStorage("appearance") private var appearance = "dark"

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .tint(.accentColor)
                .preferredColorScheme(appearance == "dark" ? .dark : appearance == "light" ? .light : nil)
                .onAppear { delegate.model = model }
        }
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.scenePhase) private var phase
    @AppStorage("lockEnabled") private var lockEnabled = false
    @State private var locked = UserDefaults.standard.bool(forKey: "lockEnabled")
    @State private var tab = 0

    var body: some View {
        ZStack {
            Group {
                if model.isConfigured {
                    TabView(selection: $tab) {
                        HomeView().tabItem { Label("Panel", systemImage: "gauge.with.dots.needle.67percent") }.tag(0)
                        LabView().tabItem { Label("Estrategias", systemImage: "flask") }.tag(1)
                        ChartsView().tabItem { Label("Gráficos", systemImage: "chart.xyaxis.line") }.tag(2)
                        ActivityView().tabItem { Label("Actividad", systemImage: "list.bullet.rectangle") }.tag(3)
                        SettingsView().tabItem { Label("Ajustes", systemImage: "gearshape") }.tag(4)
                    }
                    .sensoryFeedback(.selection, trigger: tab)
                } else {
                    NavigationStack { ConnectionView(firstRun: true) }
                }
            }
            .blur(radius: locked ? 18 : 0)
            .allowsHitTesting(!locked)

            if locked { LockView { await unlock() } }
        }
        // Se actualiza solo mientras la app está en primer plano
        .task(id: phase == .active && model.isConfigured && !locked) {
            if phase == .active && model.isConfigured && !locked { await model.autoRefresh() }
        }
        .onChange(of: phase) { _, new in
            if new == .background && lockEnabled { locked = true }
            if new == .active && locked { Task { await unlock() } }
            if new == .active { Task { await model.refreshPushStatus() } }
        }
        .task { if locked { await unlock() } }
    }

    private func unlock() async {
        let ctx = LAContext()
        var err: NSError?
        guard ctx.canEvaluatePolicy(.deviceOwnerAuthentication, error: &err) else {
            locked = false  // sin Face ID ni código configurado: no bloquear para siempre
            return
        }
        if (try? await ctx.evaluatePolicy(.deviceOwnerAuthentication,
                                          localizedReason: "Desbloquea tu bot de trading")) == true {
            withAnimation(.easeOut(duration: 0.25)) { locked = false }
        }
    }
}

struct LockView: View {
    let unlock: () async -> Void
    var body: some View {
        VStack(spacing: 18) {
            Image(systemName: "lock.shield.fill").font(.system(size: 56)).foregroundStyle(.tint)
            Text("Bot BTC bloqueado").font(.title3.bold())
            Button {
                Task { await unlock() }
            } label: {
                Label("Desbloquear", systemImage: "faceid").frame(minWidth: 180, minHeight: 44)
            }
            .buttonStyle(.borderedProminent)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(.ultraThinMaterial)
    }
}

// MARK: - Formato

enum Fmt {
    static func usd(_ v: Double?, decimals: Int = 2) -> String {
        guard let v else { return "—" }
        return v.formatted(.currency(code: "USD").precision(.fractionLength(decimals)))
    }
    static func compactUSD(_ v: Double?) -> String {
        guard let v else { return "—" }
        return abs(v) >= 100_000 ? v.formatted(.currency(code: "USD").notation(.compactName).precision(.fractionLength(1)))
                                 : usd(v, decimals: 0)
    }
    static func pct(_ v: Double?, sign: Bool = true, decimals: Int = 1) -> String {
        guard let v else { return "—" }
        let s = String(format: "%.\(decimals)f %%", v)
        return sign && v > 0 ? "+" + s : s
    }
    static func btc(_ v: Double) -> String { String(format: "%.6f BTC", v) }
    static func qty(_ v: Double) -> String {
        let a = abs(v)
        return a >= 1000 ? String(format: "%.0f", v) : a >= 1 ? String(format: "%.3f", v) : String(format: "%.6f", v)
    }
    static func date(_ d: Date) -> String {
        d.formatted(.dateTime.day().month(.abbreviated).hour().minute())
    }
    static func day(_ d: Date) -> String { d.formatted(.dateTime.day().month(.abbreviated).year()) }
    static func ago(_ d: Date?) -> String {
        guard let d else { return "nunca" }
        return d.formatted(.relative(presentation: .named))
    }
    static func minutes(_ m: Double?) -> String {
        guard let m else { return "sin datos" }
        if m < 1 { return "ahora" }
        if m < 60 { return "hace \(Int(m)) min" }
        return "hace \(Int(m / 60)) h"
    }
}
