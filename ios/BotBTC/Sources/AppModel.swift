import Foundation
import Observation
import Security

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
    var error: String?
    var loading = false
    var lastUpdate: Date?
    var equityDays = 90 { didSet { Task { await loadEquity() } } }

    var urls: [String]
    var token: String
    var isConfigured: Bool { !token.isEmpty && !urls.filter { !$0.isEmpty }.isEmpty }
    var connectedURL: String? { client.activeURL }

    private var client: APIClient

    init() {
        // Primera vez: valores grabados al compilar en la Mac (Info.plist). Luego: llavero.
        let info = Bundle.main.infoDictionary ?? [:]
        let builtURLs = (info["BotAPIURLs"] as? String ?? "").split(separator: ",").map(String.init)
        let builtToken = info["BotAPIToken"] as? String ?? ""
        let savedURLs = Keychain.get("urls")?.split(separator: ",").map(String.init)
        let u = (savedURLs?.isEmpty == false ? savedURLs : nil) ?? builtURLs.filter { !$0.hasPrefix("$(") }
        let t = Keychain.get("token") ?? (builtToken.hasPrefix("$(") ? "" : builtToken)
        urls = u
        token = t
        client = APIClient(baseURLs: u, token: t)
    }

    func saveConnection(urls: [String], token: String) {
        self.urls = urls.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
        self.token = token.trimmingCharacters(in: .whitespacesAndNewlines)
        Keychain.set("urls", self.urls.joined(separator: ","))
        Keychain.set("token", self.token)
        client = APIClient(baseURLs: self.urls, token: self.token)
        Task { await refreshAll() }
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
        guard let s = await run({ try await client.status() }) else { return }
        status = s
        lastUpdate = Date()
        async let e = try? client.equity(days: equityDays)
        async let c = try? client.chart()
        async let t = try? client.trades()
        async let ev = try? client.events()
        async let st = try? client.settings()
        equity = await e ?? equity
        chart = await c ?? chart
        trades = await t ?? trades
        events = await ev ?? events
        settings = await st ?? settings
    }

    func loadEquity() async {
        if let e = await run({ try await client.equity(days: equityDays) }) { equity = e }
    }

    func setPaused(_ paused: Bool) async {
        if let s = await run({ paused ? try await client.pause() : try await client.resume() }) {
            status = s
            events = (try? await client.events()) ?? events
        }
    }

    func resetHalt() async {
        if let s = await run({ try await client.resetHalt() }) { status = s }
    }

    func saveSettings(_ values: [String: Double]) async -> Bool {
        guard let r = await run({ try await client.saveSettings(values) }) else { return false }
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
