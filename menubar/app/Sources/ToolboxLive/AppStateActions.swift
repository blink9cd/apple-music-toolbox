// Interactive window actions on AppState: refused scrobble listing and retry,
// guided config read/save, one-click workflows, and preflight doctor checks.
//
// Excluded from coverage as a real-host seam: orchestrates CommandRunner callbacks;
// exercised by ToolboxLiveSmokeTests over a scripted runner.
import Foundation
import MenubarKitCore
import ToolboxCore

extension AppState {
  /// Sentinel key used in `panel.retryingEntries` while retrying all refused entries.
  static let retryAllKey = "__all__"

  /// Open an arbitrary file or folder path via the injected host seam.
  func openFile(_ path: String) {
    seams.openPath(path)
  }

  /// Load refused scrobbler entries via `menubar.py --mode refused-list`. `keepingError` is
  /// for the reload after an action, whose failure must stay on show.
  func loadRefused(keepingError: Bool = false) {
    guard let loaded, !panel.refusedLoading else { return }
    panel.refusedLoading = true
    if !keepingError { panel.refusedError = nil }
    seams.runner.run(ToolboxCommands.refusedList(loaded)) { [weak self] outcome in
      guard let self else { return }
      panel.refusedLoading = false
      if let failure = ToolboxCommands.commandFailure(for: outcome) {
        panel.refusedError = failure
        return
      }
      guard case .exited(_, let output, _) = outcome,
        let decoded = try? ToolboxDecoders.decodeRefusedList(output)
      else {
        panel.refusedError = "refused-list returned malformed JSON"
        return
      }
      panel.refusedDir = decoded.refusedDir
      panel.refusedEntries = decoded.entries
      panel.setAsideCount = decoded.setAsideCount ?? 0
      panel.setAsideDir = decoded.setAsideDir
      panel.setAsideEntries = decoded.setAsideEntries ?? []
    }
  }

  /// Retry one refused entry (or all entries when `entry` is nil) and refresh the list.
  func retryRefused(entry: String?) {
    let key = entry ?? Self.retryAllKey
    guard let loaded, !panel.retryingEntries.contains(key) else { return }
    panel.retryingEntries.insert(key)
    panel.refusedError = nil
    panel.refusedMessage = nil
    seams.runner.run(ToolboxCommands.refusedRetry(loaded, entry: entry)) { [weak self] outcome in
      guard let self else { return }
      panel.retryingEntries.remove(key)
      guard case .exited(_, let output, _) = outcome,
        let decoded = try? ToolboxDecoders.decodeRefusedRetry(output)
      else {
        panel.refusedError = ToolboxCommands.commandFailure(for: outcome) ?? "refused-retry failed"
        return
      }
      if !decoded.retried.isEmpty {
        panel.refusedMessage = "Moved \(decoded.retried.count) entry(s) back to queue."
      } else if decoded.failed.isEmpty {
        panel.refusedMessage = "No refused entries to retry."
      }
      if !decoded.failed.isEmpty {
        let first = decoded.failed[0]
        panel.refusedError = "\(first.filename): \(first.error)"
      }
      loadRefused(keepingError: true)
      refreshNow()
    }
  }

  /// Load all editable configs (`backup_check`, `curation_export`, `play_count_baseline`,
  /// and `scrobbler`) via `config-get`.
  func loadConfigs() {
    guard let loaded, !panel.configLoading else { return }
    panel.configLoading = true
    panel.configError = nil
    fetchConfig(loaded, target: .backupCheck, decode: ToolboxDecoders.decodeBackupConfig) {
      $0.panel.backupConfig = $1.config
      $0.panel.backupConfigExists = $1.exists
    } next: { state in
      state.fetchConfig(
        loaded, target: .curationExport, decode: ToolboxDecoders.decodeCurationConfig
      ) {
        $0.panel.curationConfig = $1.config
        $0.panel.curationConfigExists = $1.exists
      } next: { state in
        state.fetchConfig(
          loaded, target: .playCountBaseline, decode: ToolboxDecoders.decodeBaselineConfig
        ) {
          $0.panel.baselineConfig = $1.config
          $0.panel.baselineConfigExists = $1.exists
        } next: { state in
          state.fetchConfig(
            loaded, target: .scrobbler, decode: ToolboxDecoders.decodeScrobblerConfig
          ) {
            $0.panel.scrobblerConfig = $1.config
            $0.panel.scrobblerConfigExists = $1.exists
          } next: { state in
            state.panel.configLoading = false
          }
        }
      }
    }
  }

  private func fetchConfig<T>(
    _ loaded: ToolboxSettings,
    target: ConfigTarget,
    decode: @escaping (Data) throws -> T,
    apply: @escaping @MainActor (AppState, T) -> Void,
    next: @escaping @MainActor (AppState) -> Void
  ) {
    seams.runner.run(ToolboxCommands.configGet(loaded, target: target)) { [weak self] outcome in
      guard let self else { return }
      if let failure = ToolboxCommands.commandFailure(for: outcome) {
        panel.configError = failure
      } else if case .exited(_, let output, _) = outcome, let decoded = try? decode(output) {
        apply(self, decoded)
      } else {
        panel.configError = "\(target.rawValue) config-get returned malformed JSON"
      }
      next(self)
    }
  }

  /// Validate and atomically save `scrobbler.json` loopback port settings.
  func saveScrobblerConfig(_ config: ScrobblerPortConfig) {
    let issues = config.validationErrors()
    if let first = issues.first {
      panel.configError = first
      panel.configMessage = nil
      return
    }
    guard let loaded, !panel.configSaving, let json = try? config.encodedJSON() else { return }
    saveConfig(loaded, target: .scrobbler, json: json) { [weak self] saveInfo in
      self?.panel.scrobblerConfig = config
      self?.panel.scrobblerConfigExists = true
      self?.panel.configMessage = saveInfo == nil ? "Saved Scrobbler ports." : saveInfo
    }
  }

  /// Validate and atomically save `backup_check/config.json`.
  func saveBackupConfig(_ config: BackupCheckConfig) {
    let issues = config.validationErrors()
    if let first = issues.first {
      panel.configError = first
      panel.configMessage = nil
      return
    }
    guard let loaded, !panel.configSaving, let json = try? config.encodedJSON() else { return }
    saveConfig(loaded, target: .backupCheck, json: json) { [weak self] note in
      self?.panel.backupConfig = config
      self?.panel.backupConfigExists = true
      self?.panel.configMessage = note ?? "Saved Backup Check config atomically."
    }
  }

  /// Validate and atomically save `curation_export/config.json`.
  func saveCurationConfig(_ config: CurationExportConfig) {
    let issues = config.validationErrors()
    if let first = issues.first {
      panel.configError = first
      panel.configMessage = nil
      return
    }
    guard let loaded, !panel.configSaving, let json = try? config.encodedJSON() else { return }
    saveConfig(loaded, target: .curationExport, json: json) { [weak self] note in
      self?.panel.curationConfig = config
      self?.panel.curationConfigExists = true
      self?.panel.configMessage = note ?? "Saved Curation Export config atomically."
    }
  }

  /// Validate and atomically save `play_count_baseline/config.json`.
  func saveBaselineConfig(_ config: PlayCountBaselineConfig) {
    let issues = config.validationErrors()
    if let first = issues.first {
      panel.configError = first
      panel.configMessage = nil
      return
    }
    guard let loaded, !panel.configSaving, let json = try? config.encodedJSON() else { return }
    saveConfig(loaded, target: .playCountBaseline, json: json) { [weak self] note in
      self?.panel.baselineConfig = config
      self?.panel.baselineConfigExists = true
      self?.panel.configMessage = note ?? "Saved Play Count Baseline config atomically."
    }
  }

  private func saveConfig(
    _ loaded: ToolboxSettings,
    target: ConfigTarget,
    json: String,
    onSuccess: @escaping @MainActor (String?) -> Void
  ) {
    panel.configSaving = true
    panel.configError = nil
    panel.configMessage = nil
    seams.runner.run(ToolboxCommands.configSet(loaded, target: target, json: json)) {
      [weak self] outcome in
      guard let self else { return }
      panel.configSaving = false
      if let failure = ToolboxCommands.commandFailure(for: outcome) {
        panel.configError = failure
        return
      }
      var note: String?
      var agentFailed = false
      if case .exited(_, let output, _) = outcome,
        let saveResp = try? ToolboxDecoders.decodeConfigSave(output)
      {
        if saveResp.agentUpdated == true {
          note = "Saved config and updated LaunchAgent schedule."
        } else if let err = saveResp.agentError {
          agentFailed = true
          panel.configError = "Config saved, but LaunchAgent update failed: \(err)"
        }
      }
      onSuccess(note)
      if agentFailed { panel.configMessage = nil }
      refreshNow()
    }
  }

  /// Run one validated workflow action and store its structured result.
  func runWorkflow(_ kind: WorkflowKind, argsJSON: String) {
    guard let loaded, panel.runningWorkflow == nil else { return }
    panel.runningWorkflow = kind
    panel.workflowResults[kind] = nil
    panel.workflowErrors[kind] = nil
    seams.runner.run(ToolboxCommands.runWorkflow(loaded, workflow: kind, argsJSON: argsJSON)) {
      [weak self] outcome in
      guard let self else { return }
      panel.runningWorkflow = nil
      if case .exited(_, let output, _) = outcome,
        let decoded = try? ToolboxDecoders.decodeWorkflowResult(output)
      {
        panel.workflowResults[kind] = decoded
        if !decoded.succeeded {
          panel.workflowErrors[kind] = decoded.summary
        }
        return
      }
      panel.workflowErrors[kind] = ToolboxCommands.commandFailure(for: outcome) ?? "workflow failed"
    }
  }

  /// Run read-only preflight doctor checks via `menubar.py --mode doctor`.
  func loadDoctor() {
    guard let loaded, !panel.doctorLoading else { return }
    panel.doctorLoading = true
    panel.doctorError = nil
    seams.runner.run(ToolboxCommands.doctor(loaded)) { [weak self] outcome in
      guard let self else { return }
      panel.doctorLoading = false
      if case .exited(_, let output, _) = outcome,
        let decoded = try? ToolboxDecoders.decodeDoctorReport(output)
      {
        panel.doctorReport = decoded
        return
      }
      panel.doctorError = ToolboxCommands.commandFailure(for: outcome) ?? "doctor check failed"
    }
  }

  /// Dismiss the `Open HTML Status Report` error banner.
  func dismissOpenStatusFailure() { openStatusFailure = nil }

  /// Dismiss the `Refresh Now` error banner.
  func dismissRefreshFailure() { refreshFailure = nil }

  /// Dismiss the slow-refresh notice banner.
  func dismissSlowRefreshNote() { refreshWasSlow = false }

  /// Hide a `not_installed` job row until the user clicks Show Hidden.
  func hideUninstalled(_ id: String) {
    hiddenUninstalled.insert(id)
    rebuildMenu()
  }

  /// Reveal all hidden `not_installed` job rows.
  func showHiddenUninstalled() {
    hiddenUninstalled.removeAll()
    rebuildMenu()
  }

  /// Draw the menu again from what is known now.
  func rebuildMenu() { menu = MenuModel.build(menuInput) }

  var menuInput: MenuInput {
    var input = Self.input(
      standing: standing, disabled: disabled, refresh: (refreshing, refreshFailed),
      canRunCommands: loaded != nil, seams: seams)
    input.acknowledgments = acknowledgments
    input.hiddenUninstalled = hiddenUninstalled
    return input
  }

  static func input(
    standing: StateStanding,
    disabled: [String: Bool],
    refresh: (isRunning: Bool, failed: Bool),
    canRunCommands: Bool,
    seams: AppSeams
  ) -> MenuInput {
    MenuInput(
      state: standing,
      disabledLabels: disabled,
      now: seams.today(),
      calendar: .autoupdatingCurrent,
      version: seams.version,
      refreshing: refresh.isRunning,
      refreshFailed: refresh.failed,
      canRunCommands: canRunCommands)
  }
}
