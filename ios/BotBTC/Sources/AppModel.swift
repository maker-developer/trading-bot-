import Foundation
import Observation
import Security
import UIKit
import UserNotifications

/// Guarda la conexión en el llavero (Keychain) del iPhone.
enum Keychain {
    private static let service = "com.robertomejias.botbtc"

    static func get(_ key: String) -> String? {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                kSecAttrService as String: service,
                                kSecAttrAccount as String: key,
                                kSecReturnData as String: true]
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess,
              let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func set(_ key: String, _ value: String) {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                kSecAttrService as String: service,
                                kSecAttrAccount as String: key]
        SecItemDelete(q as CFDictionary)
        var add = q
        add[kSecValueData as String] = Data(value.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        SecItemAdd(add as CFDictionary, nil)
    }

    static func delete(_ key: String) {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                kSecAttrService as String: service,
                                kSecAttrAccount as String: key]
        SecItemDelete(q as CFDictionary)
    }
}

@MainActor
@Observable
final class AppModel {
    var status: BotStatus?
    var equity: [EquityPoint] = []
    var chart: [ChartPoint] = []
    var trades: [Trade] = []
    var events: [BotEvent] = []
    var settings: SettingsResponse?
    var lab: LabResponse?
    var labDetails: [String: LabStrategy] = [:]
    var reports: [Int: ReportResponse] = [:]
    var reportDays = 7 { didSet { Task { await loadReport() } } }
    var error: String?

    // Avisos push
    var pushStatus: String = "Sin activar"
    var pushToken: String? = UserDefaults.standard.string(forKey: "pushToken")
    var loading = false
    var lastUpdate: Date?
    var equityDays = 90 { didSet { Task { await loadEquity() } } }

    // En casa: API local de la Mac mini
    var urls: [String]
    var token: String
    var localConfigured: Bool { !token.isEmpty && !urls.filter { !$0.isEmpty }.isEmpty }

    // Por internet: Supabase
    var supabaseURL: String
    var supabaseKey: String
    var cloudEmail: String? { cloud?.session?.email }
    var cloudSignedIn: Bool { cloudEmail != nil }

    var isConfigured: Bool { localConfigured || cloudSignedIn }
    /// "Casa" o "Internet": por dónde llegaron los últimos datos.
    private(set) var via: String?
    var connectedVia: String { via.map { $0 == "Casa" ? "Casa (Wi-Fi, directo)" : "Internet (Supabase)" } ?? "—" }
    var connectedURL: String? { via == "Casa" ? client.activeURL : via == "Internet" ? supabaseURL : nil }

    private var client: APIClient
    private var cloud: SupabaseClient?
    private var localDownUntil: Date = .distantPast

    init() {
        // Primera vez: valores grabados al compilar en la Mac (Info.plist). Luego: llavero.
        let info = Bundle.main.infoDictionary ?? [:]
        func built(_ key: String) -> String {
            let v = (info[key] as? String ?? "").trimmingCharacters(in: .whitespaces)
            return v.hasPrefix("$(") ? "" : v
        }
        let builtURLs = built("BotAPIURLs").split(separator: ",").map(String.init)
        let savedURLs = Keychain.get("urls")?.split(separator: ",").map(String.init)
        let u = (savedURLs?.isEmpty == false ? savedURLs : nil) ?? builtURLs
        let t = Keychain.get("token") ?? built("BotAPIToken")
        urls = u
        token = t
        client = APIClient(baseURLs: u, token: t)
        supabaseURL = Keychain.get("sb_url") ?? built("SupabaseURL")
        supabaseKey = Keychain.get("sb_key") ?? built("SupabaseAnonKey")
        let saved = Keychain.get("sb_session").flatMap { try? JSONDecoder().decode(SupabaseClient.Session.self, from: Data($0.utf8)) }
        makeCloud(session: saved)
    }

    private func makeCloud(session: SupabaseClient.Session?) {
        guard supabaseURL.hasPrefix("https://"), !supabaseKey.isEmpty else { cloud = nil; return }
        let c = SupabaseClient(baseURL: supabaseURL, anonKey: supabaseKey, session: session)
        c.onSessionChange = { s in
            if let s, let d = try? JSONEncoder().encode(s) {
                Keychain.set("sb_session", String(decoding: d, as: UTF8.self))
            } else {
                Keychain.delete("sb_session")
            }
        }
        cloud = c
    }

    func saveConnection(urls: [String], token: String) {
        self.urls = urls.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
        self.token = token.trimmingCharacters(in: .whitespacesAndNewlines)
        Keychain.set("urls", self.urls.joined(separator: ","))
        Keychain.set("token", self.token)
        client = APIClient(baseURLs: self.urls, token: self.token)
        localDownUntil = .distantPast
        Task { await refreshAll() }
    }

    func signIn(url: String, key: String, email: String, password: String) async -> Bool {
        supabaseURL = url.trimmingCharacters(in: .whitespacesAndNewlines)
        supabaseKey = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard supabaseURL.hasPrefix("https://"), !supabaseKey.isEmpty else {
            error = "La dirección de Supabase debe empezar por https:// y hace falta la clave pública."
            return false
        }
        Keychain.set("sb_url", supabaseURL)
        Keychain.set("sb_key", supabaseKey)
        makeCloud(session: nil)
        guard let cloud else { return false }
        let mail = email.trimmingCharacters(in: .whitespaces)
        let ok: Bool? = await run({ try await cloud.signIn(email: mail, password: password); return true })
        guard ok == true else { return false }
        await refreshAll()
        return true
    }

    func signOut() {
        cloud?.signOut()
        if via == "Internet" { via = nil }
    }

    /// En casa usa la Mac directamente (instantáneo); si no responde, va por internet (Supabase).
    private func call<T>(_ local: (APIClient) async throws -> T,
                         _ remote: (SupabaseClient) async throws -> T) async throws -> T {
        let cloudReady = cloud?.isSignedIn == true
        if localConfigured && (!cloudReady || localDownUntil < Date()) {
            do {
                let v = try await local(client)
                via = "Casa"
                return v
            } catch APIError.unreachable(let why) {
                guard cloudReady else { throw APIError.unreachable(why) }
                localDownUntil = Date().addingTimeInterval(120)  // no reintentar la red de casa en 2 min
            }
        }
        guard let cloud, cloud.isSignedIn else {
            throw APIError.unreachable("Inicia sesión en Ajustes → Conexión para usar la app fuera de casa.")
        }
        let v = try await remote(cloud)
        via = "Internet"
        return v
    }

    private func run<T>(_ op: () async throws -> T) async -> T? {
        do {
            let v = try await op()
            error = nil
            return v
        } catch {
            self.error = error.localizedDescription
            return nil
        }
    }

    func refreshAll() async {
        guard isConfigured else { return }
        loading = true
        defer { loading = false }
        guard let s = await run({ try await call({ try await $0.status() }, { try await $0.status() }) }) else { return }
        status = s
        lastUpdate = Date()
        let days = equityDays
        equity = (try? await call({ try await $0.equity(days: days) }, { try await $0.equity(days: days) })) ?? equity
        chart = (try? await call({ try await $0.chart() }, { try await $0.chart() })) ?? chart
        trades = (try? await call({ try await $0.trades() }, { try await $0.trades() })) ?? trades
        events = (try? await call({ try await $0.events() }, { try await $0.events() })) ?? events
        settings = (try? await call({ try await $0.settings() }, { try await $0.settings() })) ?? settings
        lab = (try? await call({ try await $0.lab() }, { try await $0.lab() })) ?? lab
        await loadReport()
    }

    func loadReport() async {
        let days = reportDays
        if let r = try? await call({ try await $0.report(days: days) }, { try await $0.report(days: days) }) {
            reports[days] = r
        }
    }

    func loadLabDetail(_ id: String) async {
        if let d = await run({ try await call({ try await $0.labDetail(id) }, { try await $0.labDetail(id) }) }) {
            labDetails[id] = d
        }
    }

    // MARK: Avisos push

    /// Pide permiso y registra el iPhone en Apple; el token llega a `didRegister`.
    func enablePush() async {
        let center = UNUserNotificationCenter.current()
        let granted = (try? await center.requestAuthorization(options: [.alert, .sound, .badge])) ?? false
        guard granted else {
            pushStatus = "Permiso denegado (actívalo en Ajustes del iPhone)"
            return
        }
        pushStatus = "Registrando…"
        UIApplication.shared.registerForRemoteNotifications()
    }

    func refreshPushStatus() async {
        let s = await UNUserNotificationCenter.current().notificationSettings()
        switch s.authorizationStatus {
        case .authorized, .provisional, .ephemeral:
            if pushToken != nil {
                pushStatus = status?.health?.pushConfigured == false
                    ? "iPhone listo · falta la clave de Apple en la Mac" : "Activados"
            } else {
                pushStatus = "Permitidos, sin registrar"
            }
        case .denied: pushStatus = "Desactivados en Ajustes del iPhone"
        default: pushStatus = "Sin activar"
        }
    }

    func didRegister(token: Data) async {
        let hex = token.map { String(format: "%02x", $0) }.joined()
        pushToken = hex
        UserDefaults.standard.set(hex, forKey: "pushToken")
        let name = UIDevice.current.name
        if let r = await run({ try await call({ try await $0.registerDevice(token: hex, name: name) },
                                              { try await $0.registerDevice(token: hex, name: name) }) }) {
            pushStatus = r.pushConfigured ? "Activados" : "iPhone listo · falta la clave de Apple en la Mac"
        } else {
            pushStatus = "No se pudo registrar en el bot"
        }
    }

    func didFailToRegister(_ message: String) {
        pushStatus = "Apple no dio permiso: \(message)"
    }

    func loadEquity() async {
        let days = equityDays
        if let e = await run({ try await call({ try await $0.equity(days: days) }, { try await $0.equity(days: days) }) }) {
            equity = e
        }
    }

    func setPaused(_ paused: Bool) async {
        let s = await run({
            paused ? try await call({ try await $0.pause() }, { try await $0.pause() })
                   : try await call({ try await $0.resume() }, { try await $0.resume() })
        })
        if let s {
            status = s
            events = (try? await call({ try await $0.events() }, { try await $0.events() })) ?? events
        }
    }

    func resetHalt() async {
        if let s = await run({ try await call({ try await $0.resetHalt() }, { try await $0.resetHalt() }) }) {
            status = s
        }
    }

    func saveSettings(_ values: [String: Double]) async -> Bool {
        guard let r = await run({ try await call({ try await $0.saveSettings(values) }, { try await $0.saveSettings(values) }) })
        else { return false }
        settings = r
        await refreshAll()
        return true
    }

    /// Actualiza cada 30 s mientras la app está abierta.
    func autoRefresh() async {
        while !Task.isCancelled {
            await refreshAll()
            try? await Task.sleep(for: .seconds(30))
        }
    }
}
