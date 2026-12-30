// In-app lifecycle management, settings repair, token permission repair, System Settings
// deep-links, and banner dismissal helpers on AppState.
//
// Excluded from coverage as a real-host seam: orchestrates CommandRunner and openURL calls;
// exercised by ToolboxLiveSmokeTests over injected seams.
import Foundation
import MenubarKitCore
import ToolboxCore

extension AppState {
  /// Open a macOS System Settings Privacy & Security pane deep-link.
  func openSystemSettings(_ pane: SystemSettingsPane) {
    seams.openURL(pane.url)
  }

  /// Open the folder containing `settings.json` for manual inspection or recovery.
  func openSettingsFolder() {
    let settingsURL = FileManager.default.homeDirectoryForCurrentUser
      .appendingPathComponent(ToolboxSettings.settingsRelativePath)
    seams.openPath(settingsURL.deletingLastPathComponent().path)
  }

  /// Execute an allowlisted install, reinstall, uninstall, or retire-legacy action.
  func manageComponent(_ component: LifecycleTarget, action: LifecycleAction) {
    guard let loaded, !panel.lifecycleBusy else { return }
    panel.lifecycleBusy = true
    panel.lifecycleMessage = nil
    panel.lifecycleError = nil
    seams.runner.run(
      ToolboxCommands.manageComponent(loaded, component: component, action: action)
    ) { [weak self] outcome in
      guard let self else { return }
      panel.lifecycleBusy = false
      if case .exited(_, let output, _) = outcome,
        let decoded = try? ToolboxDecoders.decodeLifecycleResult(output)
      {
        if decoded.succeeded {
          panel.lifecycleMessage = decoded.summary
        } else {
          panel.lifecycleError = decoded.summary
        }
      } else if let failure = ToolboxCommands.commandFailure(for: outcome) {
        panel.lifecycleError = failure
      } else {
        panel.lifecycleMessage = "\(component.title) \(action.rawValue) completed."
      }
      loadDoctor()
      refreshNow()
    }
  }

  /// Atomically rewrite format-1 `settings.json` via `menubar.py --mode repair-settings`.
  func repairSettings() {
    guard let target = repairCommandSettings, !panel.lifecycleBusy else { return }
    panel.lifecycleBusy = true
    panel.lifecycleMessage = nil
    panel.lifecycleError = nil
    seams.runner.run(ToolboxCommands.repairSettings(target)) { [weak self] outcome in
      guard let self else { return }
      panel.lifecycleBusy = false
      if case .exited(_, let output, _) = outcome,
        let decoded = try? ToolboxDecoders.decodeRepairResult(output)
      {
        if decoded.succeeded {
          let summary = decoded.summary.trimmingCharacters(in: .whitespacesAndNewlines)
          let relaunch =
            "Quit and relaunch Apple Music Toolbox.app to apply the repaired settings."
          if summary.isEmpty {
            panel.lifecycleMessage = relaunch
          } else {
            let punctuated =
              summary.last.map { ".!?".contains($0) } == true ? summary : "\(summary)."
            panel.lifecycleMessage = "\(punctuated) \(relaunch)"
          }
        } else {
          panel.lifecycleError = decoded.summary
        }
      } else if let failure = ToolboxCommands.commandFailure(for: outcome) {
        panel.lifecycleError = failure
      }
      loadDoctor()
    }
  }

  /// Tighten `~/.config/listensmith/token` permissions to 0600 without reading bytes.
  func fixTokenPermissions() {
    guard let loaded, !panel.lifecycleBusy else { return }
    panel.lifecycleBusy = true
    panel.lifecycleMessage = nil
    panel.lifecycleError = nil
    seams.runner.run(ToolboxCommands.fixTokenPermissions(loaded)) { [weak self] outcome in
      guard let self else { return }
      panel.lifecycleBusy = false
      if case .exited(_, let output, _) = outcome,
        let decoded = try? ToolboxDecoders.decodeRepairResult(output)
      {
        if decoded.succeeded {
          panel.lifecycleMessage = decoded.summary
        } else {
          panel.lifecycleError = decoded.summary
        }
      } else if let failure = ToolboxCommands.commandFailure(for: outcome) {
        panel.lifecycleError = failure
      }
      loadDoctor()
    }
  }

  /// Dispatch a structured `action_id` emitted by `menubar.py --mode doctor`.
  func runDoctorAction(_ actionID: String) {
    if actionID == "fix_token_permissions" {
      fixTokenPermissions()
      return
    }
    for action in [LifecycleAction.install, .reinstall] {
      let prefix = "\(action.rawValue)_"
      guard actionID.hasPrefix(prefix) else { continue }
      let rawTarget = String(actionID.dropFirst(prefix.count))
      if let target = LifecycleTarget(rawValue: rawTarget) {
        manageComponent(target, action: action)
      }
      return
    }
  }

  /// Clear lifecycle status banners.
  func clearLifecycleMessage() { panel.lifecycleMessage = nil }
  func clearLifecycleError() { panel.lifecycleError = nil }

  /// Clear doctor, config, and workflow banners.
  func clearDoctorError() { panel.doctorError = nil }
  func clearConfigMessage() { panel.configMessage = nil }
  func clearConfigError() { panel.configError = nil }
  func clearWorkflowError(_ kind: WorkflowKind) { panel.workflowErrors[kind] = nil }
  func clearWorkflowResult(_ kind: WorkflowKind) {
    panel.workflowResults[kind] = nil
    panel.workflowErrors[kind] = nil
  }
}
