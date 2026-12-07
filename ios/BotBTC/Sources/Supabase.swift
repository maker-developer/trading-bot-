import Foundation

/// Conexión por internet: la app lee lo que el bot sube a Supabase y deja órdenes en una bandeja.
/// Solo usa la clave pública (anon) y tu sesión; la seguridad la ponen las reglas de la base
/// (cada usuario solo ve lo suyo) y el bot, que valida cada orden igual que en casa.
final class SupabaseClient {
    struct Session: Codable {
        var accessToken: String
        var refreshToken: String
        var expiresAt: Date
        var email: String
    }

    let baseURL: String
    let anonKey: String
    private(set) var session: Session?
    var onSessionChange: ((Session?) -> Void)?

    private let http: URLSession
    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    init(baseURL: String, anonKey: String, session: Session?) {
        self.baseURL = baseURL.hasSuffix("/") ? String(baseURL.dropLast()) : baseURL
        self.anonKey = anonKey
        self.session = session
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 15
        http = URLSession(configuration: cfg)
    }

    var isSignedIn: Bool { session != nil }

    // MARK: Sesión

    private struct AuthResponse: Decodable {
        let accessToken: String, refreshToken: String, expiresIn: Double
    }
    private struct AuthError: Decodable { let errorDescription: String?; let msg: String? }

    func signIn(email: String, password: String) async throws {
        try await auth(grant: "password", body: ["email": email, "password": password], email: email)
    }

    func signOut() {
        session = nil
        onSessionChange?(nil)
    }

    private func auth(grant: String, body: [String: String], email: String) async throws {
        guard let url = URL(string: "\(baseURL)/auth/v1/token?grant_type=\(grant)") else {
            throw APIError.server("La dirección de Supabase no es válida.")
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue(anonKey, forHTTPHeaderField: "apikey")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, resp) = try await send(req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            if grant == "refresh_token" { signOut(); throw APIError.unauthorized }
            let e = try? decoder.decode(AuthError.self, from: data)
            throw APIError.server(code == 400 ? "Correo o contraseña incorrectos."
                                  : e?.errorDescription ?? e?.msg ?? "Error \(code) al iniciar sesión")
        }
        let r = try decoder.decode(AuthResponse.self, from: data)
        session = Session(accessToken: r.accessToken, refreshToken: r.refreshToken,
                          expiresAt: Date().addingTimeInterval(r.expiresIn - 60), email: email)
        onSessionChange?(session)
    }

    private func validToken() async throws -> String {
        guard let s = session else { throw APIError.unauthorized }
        if s.expiresAt > Date() { return s.accessToken }
        try await auth(grant: "refresh_token", body: ["refresh_token": s.refreshToken], email: s.email)
        guard let fresh = session?.accessToken else { throw APIError.unauthorized }
        return fresh
    }

    private func send(_ req: URLRequest) async throws -> (Data, URLResponse) {
        do {
            return try await http.data(for: req)
        } catch {
            throw APIError.unreachable("Sin internet o Supabase no responde.")
        }
    }

    // MARK: REST

    private func rest(_ path: String, method: String = "GET", body: Any? = nil,
                      prefer: String? = nil, retry: Bool = true) async throws -> Data {
        guard let url = URL(string: "\(baseURL)/rest/v1/\(path)") else { throw APIError.notConfigured }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue(anonKey, forHTTPHeaderField: "apikey")
        req.setValue("Bearer \(try await validToken())", forHTTPHeaderField: "Authorization")
        if let body {
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        if let prefer { req.setValue(prefer, forHTTPHeaderField: "Prefer") }
        let (data, resp) = try await send(req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        if code == 401, retry, session != nil {
            // El token caducó antes de lo previsto: renovar una vez.
            session?.expiresAt = .distantPast
            return try await rest(path, method: method, body: body, prefer: prefer, retry: false)
        }
        if code == 401 || code == 403 { throw APIError.unauthorized }
        guard (200..<300).contains(code) else { throw APIError.server("Supabase respondió \(code).") }
        return data
    }

    // MARK: Datos del bot

    /// Trae todas las copias de una vez: [tipo: JSON].
    private func snapshots(_ kinds: [String]) async throws -> [String: Data] {
        let list = kinds.joined(separator: ",")
        let data = try await rest("bot_snapshots?select=kind,data&kind=in.(\(list))")
        guard let rows = try JSONSerialization.jsonObject(with: data) as? [[String: Any]] else { return [:] }
        var out: [String: Data] = [:]
        for row in rows {
            if let kind = row["kind"] as? String, let d = row["data"],
               let json = try? JSONSerialization.data(withJSONObject: d) {
                out[kind] = json
            }
        }
        return out
    }

    private func snapshot<T: Decodable>(_ kind: String, as: T.Type) async throws -> T {
        guard let d = try await snapshots([kind])[kind] else {
            throw APIError.server("El bot aún no ha subido datos. ¿Está activo el puente en la Mac?")
        }
        return try decoder.decode(T.self, from: d)
    }

    static func equityKind(days: Int) -> String {
        let periods = [7, 30, 90, 365, 3650]
        return "equity_\(periods.first { $0 >= days } ?? 3650)"
    }

    func status() async throws -> BotStatus { try await snapshot("status", as: BotStatus.self) }
    func equity(days: Int) async throws -> [EquityPoint] {
        try await snapshot(Self.equityKind(days: days), as: EquityResponse.self).points
    }
    func chart() async throws -> [ChartPoint] { try await snapshot("chart", as: ChartResponse.self).points }
    func trades() async throws -> [Trade] { try await snapshot("trades", as: TradesResponse.self).trades }
    func events() async throws -> [BotEvent] { try await snapshot("events", as: EventsResponse.self).events }
    func settings() async throws -> SettingsResponse { try await snapshot("settings", as: SettingsResponse.self) }
    func lab() async throws -> LabResponse { try await snapshot("lab", as: LabResponse.self) }
    func report(days: Int) async throws -> ReportResponse {
        try await snapshot("report_\([7, 30].contains(days) ? days : 0)", as: ReportResponse.self)
    }
    func labDetail(_ id: String) async throws -> LabStrategy {
        try await snapshot("lab_\(id)", as: LabStrategy.self)
    }

    // MARK: Órdenes

    private struct CommandRow: Decodable { let id: Int; let status: String }

    /// Deja la orden en la bandeja y espera a que el bot (que mira cada pocos segundos) la procese.
    private func command(_ action: String, payload: [String: Any] = [:]) async throws -> Data {
        let created = try await rest("bot_commands?select=id,status", method: "POST",
                                     body: ["action": action, "payload": payload],
                                     prefer: "return=representation")
        guard let id = try decoder.decode([CommandRow].self, from: created).first?.id else {
            throw APIError.server("No se pudo enviar la orden.")
        }
        for _ in 0..<20 {
            try await Task.sleep(for: .seconds(1.5))
            let d = try await rest("bot_commands?select=status,result&id=eq.\(id)")
            guard let row = (try JSONSerialization.jsonObject(with: d) as? [[String: Any]])?.first,
                  let status = row["status"] as? String else { continue }
            if status == "pending" { continue }
            let result = row["result"] as? [String: Any] ?? [:]
            if status == "done" { return try JSONSerialization.data(withJSONObject: result) }
            throw APIError.server(result["detail"] as? String ?? "El bot rechazó la orden.")
        }
        throw APIError.server("El bot no ha respondido aún. La orden queda en cola 10 minutos; revisa la Mac mini.")
    }

    func pause() async throws -> BotStatus { try decoder.decode(BotStatus.self, from: try await command("pause")) }
    func resume() async throws -> BotStatus { try decoder.decode(BotStatus.self, from: try await command("resume")) }
    func resetHalt() async throws -> BotStatus {
        try decoder.decode(BotStatus.self, from: try await command("reset_halt"))
    }
    func saveSettings(_ values: [String: Double]) async throws -> SettingsResponse {
        try decoder.decode(SettingsResponse.self, from: try await command("settings", payload: values))
    }
    func registerDevice(token: String, name: String) async throws -> DeviceResponse {
        try decoder.decode(DeviceResponse.self,
                           from: try await command("register_device", payload: ["token": token, "name": name]))
    }
}
