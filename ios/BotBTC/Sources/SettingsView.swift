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

                if let s = model.status {
                    Section("Bot") {
                        LabeledContent("Modo", value: s.mode == "live" ? "Dinero real" : "Papel (simulación)")
                        LabeledContent("Mercado", value: "\(s.symbol) · \(s.exchange.capitalized)")
                        LabeledContent("Estrategia", value: "Tendencia, media ~50 días")
                        LabeledContent("Velas", value: s.timeframe)
                    }
                }

                Section("Conexión") {
                    LabeledContent("Conectado a", value: model.connectedURL ?? "—")
                    NavigationLink("Cambiar conexión") { ConnectionView(firstRun: false) }
                }
            }
            .navigationTitle("Ajustes")
            .refreshable { await model.refreshAll() }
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

    var body: some View {
        Form {
            if firstRun {
                Section {
                    Text("Conecta la app con el bot de tu Mac mini. Los datos los encuentras en la Mac con: tradingbot-api --show-token")
                        .font(.subheadline)
                }
            }
            Section {
                TextField("http://100.x.y.z:8600", text: $urlsText, axis: .vertical)
                    .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
            } header: {
                Text("Direcciones (una por línea)")
            } footer: {
                Text("Pon primero la de Tailscale (funciona fuera de casa) y luego la de tu Wi-Fi.")
            }
            Section("Clave") {
                SecureField("Clave de la API", text: $token)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
            }
            Button("Guardar y conectar") {
                model.saveConnection(urls: urlsText.components(separatedBy: .newlines), token: token)
                if !firstRun { dismiss() }
            }
            .disabled(urlsText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || token.isEmpty)
        }
        .navigationTitle("Conexión")
        .onAppear {
            urlsText = model.urls.joined(separator: "\n")
            token = model.token
        }
    }
}
