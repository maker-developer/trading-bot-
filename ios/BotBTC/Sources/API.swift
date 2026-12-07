import Foundation

// MARK: - Modelos (mismo formato que src/tradingbot/api.py)

struct BotStatus: Decodable {
    let mode: String
    let symbol: String
    let exchange: String
    let timeframe: String
    let strategy: String
    let price: Double?
    let sma: Double?
    let priceVsSmaPct: Double?
    let bandPct: Double
    let volAnnualPct: Double?
    let spreadBps: Double?
    let signal: Int?
    let cash: Double
    let btc: Double
    let equity: Double
    let startEquity: Double
    let pnlPct: Double
    let drawdownPct: Double
    let entryPrice: Double?
    let paused: Bool
    let halted: Bool
    let lastStep: String?
    let lastCandle: String?
    let settings: [String: Double]
    let serverTime: String
    let health: Health?

    var lastStepDate: Date? { lastStep.flatMap(parseDate) }
    var isStale: Bool { (lastStepDate.map { Date().timeIntervalSince($0) } ?? .infinity) > 600 }
    var inPosition: Bool { signal == 1 && btc > 0 }
}

struct Health: Decodable {
    let botOk: Bool
    let botAgeMin: Double?
    let labOk: Bool
    let labAgeMin: Double?
    let pushDevices: Int
    let pushConfigured: Bool
}

// MARK: Laboratorio

struct LabResponse: Decodable {
    let available: Bool
    let strategies: [LabStrategy]
    let signals: [String: Double]?
    let lastStep: String?
    let lastRebalance: String?
    let btcSinceStartPct: Double?
    let benchSince: String?
    var benchDate: Date? { benchSince.flatMap(parseDate) }
    var lastStepDate: Date? { lastStep.flatMap(parseDate) }
}

struct LabStrategy: Decodable, Identifiable {
    let id: String
    let name: String
    let summary: String
    let risk: String
    let equity: Double
    let start: Double
    let pnlPct: Double
    let changeDayPct: Double
    let drawdownPct: Double
    let gross: Double
    let net: Double
    let halted: Bool
    let started: String?
    let lastRebalance: String?
    let spark: [Double]
    let positions: [LabPosition]
    let sleeves: [LabSleeve]
    let equityPoints: [LabPoint]?
    let fills: [LabFill]?

    var longExposure: Double { positions.filter { $0.weight > 0 }.reduce(0) { $0 + $1.weight } }
    var shortExposure: Double { positions.filter { $0.weight < 0 }.reduce(0) { $0 - $1.weight } }
    var startedDate: Date? { started.flatMap(parseDate) }
}

struct LabPosition: Decodable, Identifiable {
    let sleeve: String, symbol: String, qty: Double, price: Double, value: Double
    let weight: Double, venue: String, signal: Double?
    var id: String { sleeve + symbol }
    var coin: String { symbol.components(separatedBy: "/").first ?? symbol }
}

struct LabSleeve: Decodable, Identifiable {
    let name: String, weight: Double, venue: String, symbols: Int, maxGross: Double, longOnly: Bool
    var id: String { name }
}

struct LabPoint: Decodable, Identifiable {
    let t: String, equity: Double, idx: Double, btcIdx: Double?
    var id: String { t }
    var date: Date { parseDate(t) ?? .distantPast }
}

struct LabFill: Decodable, Identifiable {
    let t: String, sleeve: String, symbol: String, side: String, qty: Double, price: Double
    let usd: Double, fee: Double, reason: String
    var id: String { t + symbol + side + sleeve }
    var date: Date { parseDate(t) ?? .distantPast }
    var coin: String { symbol.components(separatedBy: "/").first ?? symbol }
}

// MARK: Resumen: ¿quién va ganando?

struct ReportResponse: Decodable {
    let days: Int
    let generated: String
    let headline: String
    let rows: [ReportRow]
}

struct ReportRow: Decodable, Identifiable {
    let id: String
    let name: String
    let kind: String          // bot · lab · ref (mantener BTC)
    let rank: Int
    let retPct: Double
    let maxDdPct: Double
    let since: String
    let risk: String?
    let halted: Bool?
    var isReference: Bool { kind == "ref" }
}

struct DeviceResponse: Decodable { let devices: Int; let pushConfigured: Bool }

struct EquityPoint: Decodable, Identifiable {
    let t: String, equity: Double, price: Double, botIdx: Double, holdIdx: Double
    var id: String { t }
    var date: Date { parseDate(t) ?? .distantPast }
}

struct ChartPoint: Decodable, Identifiable {
    let t: String, close: Double, sma: Double?
    var id: String { t }
    var date: Date { parseDate(t) ?? .distantPast }
}

struct Trade: Decodable, Identifiable {
    let t: String, side: String, qty: Double, price: Double, usd: Double, fee: Double
    let reason: String, mode: String
    var id: String { t + side + String(qty) }
    var date: Date { parseDate(t) ?? .distantPast }
    var isBuy: Bool { side == "buy" }
    var reasonText: String {
        switch reason {
        case "signal": return "Señal de la estrategia"
        case "stop_loss": return "Stop de emergencia"
        case "halt": return "Parada por caída máxima"
        default: return reason
        }
    }
}

struct BotEvent: Decodable, Identifiable {
    let t: String, level: String, message: String
    var id: String { t + message }
    var date: Date { parseDate(t) ?? .distantPast }
}

struct SettingsResponse: Decodable {
    let settings: [String: Double]
    let bounds: [String: [Double]]
}

struct EquityResponse: Decodable { let points: [EquityPoint] }
struct ChartResponse: Decodable { let points: [ChartPoint] }
struct TradesResponse: Decodable { let trades: [Trade] }
struct EventsResponse: Decodable { let events: [BotEvent] }
private struct ErrorResponse: Decodable { let detail: String }

func parseDate(_ s: String) -> Date? {
    let iso = s.replacingOccurrences(of: " ", with: "T")
    let f = ISO8601DateFormatter()
    f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    if let d = f.date(from: iso) { return d }
    f.formatOptions = [.withInternetDateTime]
    return f.date(from: iso)
}

// MARK: - Cliente

enum APIError: LocalizedError {
    case notConfigured, unauthorized, unreachable(String), server(String)
    var errorDescription: String? {
        switch self {
        case .notConfigured: return "Falta configurar la conexión con el bot."
        case .unauthorized: return "La clave no es válida. Revísala en Ajustes."
        case .unreachable(let why): return "No se pudo conectar con la Mac mini. \(why)"
        case .server(let msg): return msg
        }
    }
}

/// Prueba las direcciones en orden (Tailscale, red de casa...) y recuerda la que funcionó.
final class APIClient {
    var baseURLs: [String]
    var token: String
    private(set) var activeURL: String?
    private let session: URLSession
    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    init(baseURLs: [String], token: String) {
        self.baseURLs = baseURLs
        self.token = token
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 8
        cfg.waitsForConnectivity = false
        session = URLSession(configuration: cfg)
    }

    private func request(_ path: String, method: String = "GET", body: Data? = nil) async throws -> Data {
        let urls = baseURLs.map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        guard !urls.isEmpty, !token.isEmpty else { throw APIError.notConfigured }
        let ordered = activeURL.map { a in [a] + urls.filter { $0 != a } } ?? urls
        var lastError = "Comprueba que estás en el Wi-Fi de casa."
        for base in ordered {
            guard let url = URL(string: base.hasSuffix("/") ? String(base.dropLast()) + path : base + path) else { continue }
            var req = URLRequest(url: url)
            req.httpMethod = method
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            if let body {
                req.httpBody = body
                req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            }
            do {
                let (data, resp) = try await session.data(for: req)
                let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
                activeURL = base
                if code == 401 { throw APIError.unauthorized }
                guard (200..<300).contains(code) else {
                    let msg = (try? decoder.decode(ErrorResponse.self, from: data).detail) ?? "Error \(code)"
                    throw APIError.server(msg)
                }
                return data
            } catch let e as APIError {
                throw e
            } catch {
                lastError = error.localizedDescription
                continue
            }
        }
        throw APIError.unreachable(lastError)
    }

    func status() async throws -> BotStatus {
        try decoder.decode(BotStatus.self, from: try await request("/api/status"))
    }
    func equity(days: Int) async throws -> [EquityPoint] {
        try decoder.decode(EquityResponse.self, from: try await request("/api/equity?days=\(days)")).points
    }
    func chart() async throws -> [ChartPoint] {
        try decoder.decode(ChartResponse.self, from: try await request("/api/chart")).points
    }
    func trades() async throws -> [Trade] {
        try decoder.decode(TradesResponse.self, from: try await request("/api/trades")).trades
    }
    func events() async throws -> [BotEvent] {
        try decoder.decode(EventsResponse.self, from: try await request("/api/events")).events
    }
    func pause() async throws -> BotStatus {
        try decoder.decode(BotStatus.self, from: try await request("/api/pause", method: "POST"))
    }
    func resume() async throws -> BotStatus {
        try decoder.decode(BotStatus.self, from: try await request("/api/resume", method: "POST"))
    }
    func resetHalt() async throws -> BotStatus {
        try decoder.decode(BotStatus.self, from: try await request("/api/reset-halt", method: "POST"))
    }
    func settings() async throws -> SettingsResponse {
        try decoder.decode(SettingsResponse.self, from: try await request("/api/settings"))
    }
    func lab() async throws -> LabResponse {
        try decoder.decode(LabResponse.self, from: try await request("/api/lab"))
    }
    func labDetail(_ id: String) async throws -> LabStrategy {
        try decoder.decode(LabStrategy.self, from: try await request("/api/lab/\(id)"))
    }
    func report(days: Int) async throws -> ReportResponse {
        try decoder.decode(ReportResponse.self, from: try await request("/api/report?days=\(days)"))
    }
    func registerDevice(token: String, name: String) async throws -> DeviceResponse {
        let body = try JSONSerialization.data(withJSONObject: ["token": token, "name": name])
        return try decoder.decode(DeviceResponse.self,
                                  from: try await request("/api/devices", method: "POST", body: body))
    }
    func saveSettings(_ values: [String: Double]) async throws -> SettingsResponse {
        let body = try JSONSerialization.data(withJSONObject: values)
        return try decoder.decode(SettingsResponse.self,
                                  from: try await request("/api/settings", method: "PUT", body: body))
    }
}
