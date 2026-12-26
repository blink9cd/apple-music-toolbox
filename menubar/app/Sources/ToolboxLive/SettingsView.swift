// The Settings disclosure content: switches for each installed toolbox job and Start at login.
//
// Excluded from coverage as a real-host seam: SwiftUI switch wiring only.
import MenubarKitViews
import SwiftUI
import ToolboxCore

/// Settings switches for installed job LaunchAgents and Start at login.
struct SettingsView: View {
  @ObservedObject var state: AppState

  var body: some View {
    SettingsStack {
      if !state.menu.installedJobs.isEmpty {
        SectionHeader("JOBS")
        ForEach(state.menu.installedJobs, id: \.id) { job in
          let isOn = state.isAgentOn(job.label)
          switchRow(
            id: job.label,
            name: job.title,
            isOn: isOn,
            action: { state.setAgent(label: job.label, on: !isOn) })
        }
      }
      SectionHeader("APP")
      switchRow(
        id: AppState.loginID,
        name: "Start at login",
        isOn: state.loginOn,
        action: { state.setLogin(on: !state.loginOn) })
    }
  }

  @ViewBuilder
  private func switchRow(id: String, name: String, isOn: Bool, action: @escaping () -> Void)
    -> some View
  {
    let key = AppState.switchKey(id)
    SwitchRow(
      name: name,
      isOn: isOn,
      pending: state.pending.contains(key),
      failure: state.failures[key],
      action: action
    )
    .disabled(!state.canRunCommands)
    if let failure = state.failures[key] {
      HStack(spacing: 0) {
        NoteLine(text: failure)
        Spacer(minLength: 4)
        Button("Dismiss") { state.clearFailure(key) }
          .buttonStyle(.link)
          .font(.caption)
      }
      .padding(.trailing, 6)
    }
  }
}
