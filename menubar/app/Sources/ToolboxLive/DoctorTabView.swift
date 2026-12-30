// Doctor tab: read-only preflight checks paired with allowlisted in-app Install, Reinstall,
// Fix Token Permissions, Repair settings.json, Retire Legacy, and System Settings buttons.
//
// Excluded from coverage as a real-host seam: SwiftUI layout wiring only.
import SwiftUI
import ToolboxCore

struct DoctorTabView: View {
  @ObservedObject var state: AppState

  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 16) {
        HStack {
          VStack(alignment: .leading, spacing: 4) {
            Text("Preflight & Doctor")
              .font(.title2.bold())
            Text(
              "Verifies prerequisites, LaunchAgents, and token permissions without reading secrets."
            )
            .font(.caption)
            .foregroundStyle(.secondary)
          }
          Spacer()
          Button("Open Settings Folder") { state.openSettingsFolder() }
          Button("Repair settings.json") { state.repairSettings() }
            .disabled(!state.canRepairSettings || state.panel.lifecycleBusy)
          Button {
            state.loadDoctor()
          } label: {
            Label(
              state.panel.doctorLoading ? "Checking…" : "Run Preflight Checks",
              systemImage: "stethoscope")
          }
          .disabled(!state.canRunCommands || state.panel.doctorLoading)
        }

        if let error = state.panel.doctorError {
          bannerRow(error, color: .red) { state.clearDoctorError() }
        }
        if let message = state.panel.lifecycleMessage {
          bannerRow(message, color: .green) { state.clearLifecycleMessage() }
        }
        if let err = state.panel.lifecycleError {
          bannerRow(err, color: .red) { state.clearLifecycleError() }
        }

        if let report = state.panel.doctorReport {
          ForEach(report.checks) { check in
            GroupBox {
              HStack(alignment: .top, spacing: 10) {
                Image(systemName: iconName(check.status))
                  .foregroundStyle(iconColor(check.status))
                VStack(alignment: .leading, spacing: 2) {
                  Text(check.title).font(.headline)
                  Text(check.detail)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                }
                Spacer()
                checkActionButton(check)
              }
              .padding(4)
            }
          }
        } else if !state.panel.doctorLoading {
          Text("Click Run Preflight Checks to inspect your environment.")
            .foregroundStyle(.secondary)
        }
      }
      .padding(20)
    }
  }

  @ViewBuilder private func checkActionButton(_ check: DoctorCheck) -> some View {
    if let actionID = check.actionID {
      Button(actionLabel(actionID)) { state.runDoctorAction(actionID) }
        .disabled(!state.canRunCommands || state.panel.lifecycleBusy)
    }
    if let pane = SystemSettingsPane.recommended(for: check.detail) {
      Button(pane.buttonTitle) { state.openSystemSettings(pane) }
    }
    if check.id == "runner", shouldOfferRetireLegacy(check) {
      Button("Retire Legacy") { state.manageComponent(.runner, action: .retireLegacy) }
        .disabled(!state.canRunCommands || state.panel.lifecycleBusy)
    }
  }

  private func shouldOfferRetireLegacy(_ check: DoctorCheck) -> Bool {
    var notes = [check.detail]
    if let runner = state.standing.snapshot?.runner {
      notes.append(runner.summary)
      notes.append(contentsOf: runner.reasons)
    }
    return LifecycleAction.suggestsRetireLegacy(notes)
  }

  private func actionLabel(_ actionID: String) -> String {
    if actionID == "fix_token_permissions" { return "Fix Permissions (0600)" }
    if actionID.hasPrefix("reinstall_") { return "Reinstall" }
    if actionID.hasPrefix("install_") { return "Install" }
    return "Fix"
  }

  private func bannerRow(
    _ text: String, color: Color, onDismiss: @escaping @MainActor () -> Void
  ) -> some View {
    HStack {
      Text(text).font(.callout).foregroundStyle(color)
      Spacer()
      Button("Dismiss", action: onDismiss).buttonStyle(.link)
    }
  }

  private func iconName(_ status: DoctorStatus) -> String {
    switch status {
    case .healthy: "checkmark.circle.fill"
    case .warn: "exclamationmark.triangle.fill"
    case .error: "xmark.octagon.fill"
    }
  }

  private func iconColor(_ status: DoctorStatus) -> Color {
    switch status {
    case .healthy: .green
    case .warn: .orange
    case .error: .red
    }
  }
}
