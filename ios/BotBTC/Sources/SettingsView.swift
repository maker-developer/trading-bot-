import SwiftUI

/// Ajustes de riesgo que la app puede cambiar (la API valida los límites).
private struct RiskSetting: Identifiable {
    let key: String, title: String, help: String
    var id: String { key }
}

private let riskSettings = [
    RiskSetting(key: "stop_loss_pct", title: "Stop de emergencia",
                help: "Vende si BTC cae este porcentaje desde la compra."),
    RiskSetting(key: "max_daily_loss_pct", title: "Pérdida diaria máxima",
                help: "Si el capital cae esto en un día, no compra más ese día."),
    RiskSetting(key: "max_position_pct", title: "Capital máximo en BTC",
                help: "Qué parte del capital puede estar en BTC a la vez."),
    RiskSetting(key: "target_vol_annual", title: "Volatilidad objetivo",
                help: "Si BTC está más agitado que esto, compra menos."),
]

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @State private var values: [String: Double] = [:]
    @State private var saving = false
    @State private var saved = false
    @AppStorage("lockEnabled") private var lockEnabled = false
    @AppStorage("appearance") private var appearance = "dark"

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    if let s = model.settings {
                        ForEach(riskSettings) { r in
                            let b = s.bounds[r.key] ?? [0, 1]
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Text(r.title)
                                    Spacer()
                                    Text(Fmt.pct((values[r.key] ?? s.settings[r.key] ?? 0) * 100, sign: false, decimals: 0))
                                        .monospacedDigit().foregroundStyle(.secondary)
                                }
                                Slider(value: binding(r.key, current: s.settings[r.key] ?? b[0]),
                                       in: b[0]...b[1], step: 0.01)
                                Text(r.help).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                        Button {
                            Task {
                                saving = true
                                saved = await model.saveSettings(values)
                                saving = false
                                if saved { values = [:] }
                            }
                        } label: {
                            HStack {
                                Text(saving ? "Guardando…" : "Guardar cambios")
                                if saved && values.isEmpty { Spacer(); Image(systemName: "checkmark") }
                            }
                        }
                        .disabled(values.isEmpty || saving)
                    } else {
                        Text("Conectando…").foregroundStyle(.secondary)
                    }
                } header: {
                    Text("Capa de riesgo")
                } footer: {
                    Text("Los límites están fijados en el bot: la app no puede desactivar las protecciones ni pasar a dinero real.")
                }

                Section {
                    LabeledContent("Estado", value: model.pushStatus)
                    Button {
                        Task { await model.enablePush() }
                    } label: {
                        Label(model.pushToken == nil ? "Activar avisos en este iPhone" : "Volver a registrar este iPhone",
                              systemImage: "bell.badge")
                    }
                } header: {
                    Text("Avisos")
                } footer: {
                    Text("Compras, ventas, paradas por riesgo y si el bot deja de responder, en la pantalla de bloqueo. "
                         + "La Mac necesita una clave de Apple para enviarlos (GUIA.md, paso 5d).")
                }

                Section("Seguridad y apariencia") {
                    Toggle(isOn: $lockEnabled) { Label("Bloquear con Face ID", systemImage: "faceid") }
                    Picker(selection: $appearance) {
                        Text("Oscura").tag("dark")
                        Text("Clara").tag("light")
                        Text("Como el iPhone").tag("system")
                    } label: { Label("Apariencia", systemImage: "circle.lefthalf.filled") }
                }

                if let s = model.status {
                    Section("Bot") {
                        LabeledContent("Modo", value: s.mode == "live" ? "Dinero real" : "Papel (simulación)")
                        LabeledContent("Mercado", value: "\(s.symbol) · \(s.exchange.capitalized)")
                        LabeledContent("Estrategia", value: "Tendencia, media ~50 días")
                        LabeledContent("Velas", value: s.timeframe)
                    }
                }

                Section("Conexión") {
                    LabeledContent("Vía", value: model.connectedVia)
                    LabeledContent("Conectado a", value: model.connectedURL ?? "—")
                    NavigationLink("Cambiar conexión") { ConnectionView(firstRun: false) }
                }

                Section {
                    LabeledContent("Versión", value: Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "—")
                } footer: {
                    Text("El modo de dinero real solo se puede activar en la Mac, nunca desde la app.")
                }
            }
            .navigationTitle("Ajustes")
            .refreshable { await model.refreshAll() }
            .task { await model.refreshPushStatus() }
        }
    }

    private func binding(_ key: String, current: Double) -> Binding<Double> {
        Binding(get: { values[key] ?? current },
                set: { values[key] = ($0 * 100).rounded() / 100; saved = false })
    }
}

struct ConnectionView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let firstRun: Bool
    @State private var urlsText = ""
    @State private var token = ""
    @State private var sbURL = ""
    @State private var sbKey = ""
    @State private var email = ""
    @State private var password = ""
    @State private var signingIn = false

    var body: some View {
        Form {
            if firstRun {
                Section {
                    Text("Conecta la app con tu bot. Por internet funciona desde cualquier lugar; en casa va directo a la Mac mini y es instantáneo. Puedes usar las dos: la app elige sola.")
                        .font(.subheadline)
                }
            }

            Section {
                if let mail = model.cloudEmail {
                    LabeledContent("Sesión", value: mail)
                    Button("Cerrar sesión", role: .destructive) { model.signOut() }
                } else {
                    TextField("https://xxxx.supabase.co", text: $sbURL)
                        .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                    SecureField("Clave pública (anon)", text: $sbKey)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    TextField("Correo", text: $email)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        .keyboardType(.emailAddress).textContentType(.username)
                    SecureField("Contraseña", text: $password).textContentType(.password)
                    Button(signingIn ? "Entrando…" : "Iniciar sesión") {
                        Task {
                            signingIn = true
                            let ok = await model.signIn(url: sbURL, key: sbKey, email: email, password: password)
                            signingIn = false
                            if ok { password = ""; if !firstRun { dismiss() } }
                        }
                    }
                    .disabled(signingIn || sbURL.isEmpty || sbKey.isEmpty || email.isEmpty || password.isEmpty)
                    if let err = model.error, !signingIn { Text(err).font(.footnote).foregroundStyle(.red) }
                }
            } header: {
                Text("Por internet (Supabase)")
            } footer: {
                Text("El usuario se crea en la Mac con: tradingbot-sync --create-user")
            }

            Section {
                TextField("http://mac-mini.local:8600", text: $urlsText, axis: .vertical)
                    .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                SecureField("Clave de la API", text: $token)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                Button("Guardar") {
                    model.saveConnection(urls: urlsText.components(separatedBy: .newlines), token: token)
                    if !firstRun { dismiss() }
                }
                .disabled(urlsText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || token.isEmpty)
            } header: {
                Text("En casa (Wi-Fi)")
            } footer: {
                Text("Direcciones de la Mac mini, una por línea. La clave se ve en la Mac con: tradingbot-api --show-token")
            }
        }
        .navigationTitle("Conexión")
        .onAppear {
            urlsText = model.urls.joined(separator: "\n")
            token = model.token
            sbURL = model.supabaseURL
            sbKey = model.supabaseKey
            if email.isEmpty { email = model.cloudEmail ?? "" }
        }
    }
}
