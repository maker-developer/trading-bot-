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

    var lastStepDate: Date? { lastStep.flatMap(parseDate) }
    var isStale: Bool { (lastStepDate.map { Date().timeIntervalSince($0) } ?? .infinity) > 600 }
    var inPosition: Bool { signal == 1 && btc > 0 }
}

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

private struct EquityResponse: Decodable { let points: [EquityPoint] }
private struct ChartResponse: Decodable { let points: [ChartPoint] }
private struct TradesResponse: Decodable { let trades: [Trade] }
private struct EventsResponse: Decodable { let events: [BotEvent] }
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
        var lastError = "Comprueba que estás en el Wi-Fi de casa o con Tailscale activo."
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
    func saveSettings(_ values: [String: Double]) async throws -> SettingsResponse {
        let body = try JSONSerialization.data(withJSONObject: values)
        return try decoder.decode(SettingsResponse.self,
                                  from: try await request("/api/settings", method: "PUT", body: body))
    }
}
