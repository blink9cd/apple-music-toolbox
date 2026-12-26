// Per-agent and Start at login switches, and launchd's override table behind them.
//
// Excluded from coverage as a real-host seam: orchestrates CommandRunner callbacks;
// exercised by ToolboxLiveSmokeTests over a scripted runner.
import Foundation
import MenubarKitCore
import ToolboxCore

extension AppState {
  /// Refresh launchd override state via `launchctl print-disabled`.
  func refreshSwitches(then finished: (@MainActor () -> Void)? = nil) {
    seams.runner.run(ToolboxCommands.printDisabled(uid: seams.uid)) { [weak self] outcome in
      if case .exited(code: 0, output: let output, errorTail: _) = outcome {
        self?.disabled = LaunchdOverrides.parse(output)
        self?.reload()
      }
      finished?()
    }
  }

  /// Switch a job's LaunchAgent on or off.
  func setAgent(label: String, on turnOn: Bool) {
    let key = Self.switchKey(label)
    guard let loaded, !pending.contains(key) else { return }
    performSwitch(key, ToolboxCommands.switchAgent(loaded, label: label, on: turnOn)) {}
  }

  /// Switch Start at login on or off, quitting after a successful disable.
  func setLogin(on turnOn: Bool) {
    let key = Self.switchKey(Self.loginID)
    guard let loaded, !pending.contains(key) else { return }
    performSwitch(key, ToolboxCommands.loginToggle(loaded, on: turnOn)) { [weak self] in
      if LoginToggle.quitsAfter(turningOn: turnOn) { self?.seams.quit() }
    }
  }

  private func performSwitch(
    _ id: String, _ command: Command, succeeded: @escaping @MainActor () -> Void
  ) {
    pending.insert(id)
    failures[id] = nil
    seams.runner.run(command) { [weak self] outcome in
      guard let self else { return }
      if let failure = ToolboxCommands.switchFailure(for: outcome) {
        failures[id] = failure
      } else {
        succeeded()
      }
      refreshSwitches { [weak self] in self?.pending.remove(id) }
    }
  }
}
