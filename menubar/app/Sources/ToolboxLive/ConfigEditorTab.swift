// Config tab: guided form UI for viewing and editing backup_check, curation_export,
// and play_count_baseline settings with live validation, native folder pickers,
// lifecycle buttons, and atomic saves.
//
// Excluded from coverage as a real-host seam: SwiftUI and NSOpenPanel wiring only.
import AppKit
import MenubarKitCore
import MenubarKitViews
import SwiftUI
import ToolboxCore

struct ConfigEditorTab: View {
  @ObservedObject var state: AppState
  @State private var newWatchedPath = ""

  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 20) {
        HStack {
          VStack(alignment: .leading, spacing: 4) {
            Text("Job Configuration")
              .font(.title2.bold())
            Text(
              "Validated and saved atomically (mode 0600). Installed LaunchAgents update "
                + "automatically when schedule times change; use Reinstall to rebuild an agent."
            )
            .font(.caption)
            .foregroundStyle(.secondary)
          }
          Spacer()
          Button {
            state.loadConfigs()
          } label: {
            Label(state.panel.configLoading ? "Loading…" : "Reload", systemImage: "arrow.clockwise")
          }
          .disabled(!state.canRunCommands || state.panel.configLoading)
        }

        if let message = state.panel.configMessage {
          configBanner(message, color: .green) { state.clearConfigMessage() }
        }
        if let error = state.panel.configError {
          configBanner(error, color: .red) { state.clearConfigError() }
        }
        if let message = state.panel.lifecycleMessage {
          configBanner(message, color: .green) { state.clearLifecycleMessage() }
        }
        if let error = state.panel.lifecycleError {
          configBanner(error, color: .red) { state.clearLifecycleError() }
        }

        backupSection
        curationSection
        baselineSection
      }
      .padding(20)
    }
  }

  private var backupSection: some View {
    let errors = state.panel.backupConfig.validationErrors()
    let dirty =
      !state.panel.backupConfigExists
      || state.panel.backupConfig != state.panel.savedBackupConfig
    return GroupBox("Backup Check (backup_check/config.json)") {
      VStack(alignment: .leading, spacing: 10) {
        Text("Watched Music Folders").font(.subheadline.bold())
        if state.panel.backupConfig.paths.isEmpty {
          Text("No watched folders configured.").font(.caption).foregroundStyle(.secondary)
        } else {
          ForEach(Array(state.panel.backupConfig.paths.enumerated()), id: \.offset) { index, path in
            HStack {
              Text(path).font(.caption.monospaced()).textSelection(.enabled)
              Spacer()
              Button(role: .destructive) {
                state.panel.backupConfig.paths.remove(at: index)
              } label: {
                Image(systemName: "trash")
              }
              .accessibilityLabel("Remove \(path)")
              .buttonStyle(.borderless)
            }
          }
        }
        HStack {
          TextField("Absolute folder path", text: $newWatchedPath)
            .textFieldStyle(.roundedBorder)
          Button("Browse…") {
            if let picked = pickDirectory() { newWatchedPath = picked }
          }
          Button("Add") {
            let trimmed = newWatchedPath.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty {
              state.panel.backupConfig.paths.append(trimmed)
              newWatchedPath = ""
            }
          }
          .disabled(newWatchedPath.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }

        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 8) {
          GridRow {
            Text("Max backup age (days, 0 = skip):")
            unboundedIntField(
              value: $state.panel.backupConfig.maxBackupAgeDays,
              minimum: 0,
              label: "Max backup age in days")
          }
          GridRow {
            Text("Max status age (days):")
            unboundedIntField(
              value: $state.panel.backupConfig.maxStatusAgeDays,
              minimum: 1,
              label: "Max status age in days")
          }
          GridRow {
            Text("Daily run time (local):")
            HStack {
              Stepper(
                String(format: "%02d h", state.panel.backupConfig.hour),
                value: $state.panel.backupConfig.hour, in: 0...23)
              Stepper(
                String(format: "%02d m", state.panel.backupConfig.minute),
                value: $state.panel.backupConfig.minute, in: 0...59)
            }
          }
        }

        validationIssues(errors)
        if dirty && errors.isEmpty {
          Text("Save changes before installing or reinstalling.")
            .font(.caption)
            .foregroundStyle(.secondary)
        }
        HStack {
          lifecycleButtons(.backupCheck, canInstall: errors.isEmpty && !dirty)
          Spacer()
          Button(state.panel.configSaving ? "Saving…" : "Save Backup Check Config") {
            state.saveBackupConfig(state.panel.backupConfig)
          }
          .disabled(!state.canRunCommands || state.panel.configSaving || !errors.isEmpty)
        }
      }
      .padding(8)
    }
  }

  private var curationSection: some View {
    let errors = state.panel.curationConfig.validationErrors()
    let dirty =
      !state.panel.curationConfigExists
      || state.panel.curationConfig != state.panel.savedCurationConfig
    return GroupBox("Curation Export (curation_export/config.json)") {
      VStack(alignment: .leading, spacing: 10) {
        HStack {
          Text("Output directory:")
          TextField("Absolute backup folder path", text: $state.panel.curationConfig.outputDir)
            .textFieldStyle(.roundedBorder)
          Button("Browse…") {
            if let picked = pickDirectory() { state.panel.curationConfig.outputDir = picked }
          }
        }

        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 8) {
          GridRow {
            Text("Keep snapshots (0 = keep all):")
            unboundedIntField(
              value: $state.panel.curationConfig.keep,
              minimum: 0,
              label: "Keep snapshots count")
          }
          GridRow {
            Text("Max snapshot age (days):")
            unboundedIntField(
              value: $state.panel.curationConfig.maxAgeDays,
              minimum: 1,
              label: "Max snapshot age in days")
          }
          GridRow {
            Text("Daily run time (local):")
            HStack {
              Stepper(
                String(format: "%02d h", state.panel.curationConfig.hour),
                value: $state.panel.curationConfig.hour, in: 0...23)
              Stepper(
                String(format: "%02d m", state.panel.curationConfig.minute),
                value: $state.panel.curationConfig.minute, in: 0...59)
            }
          }
        }

        validationIssues(errors)
        if dirty && errors.isEmpty {
          Text("Save changes before installing or reinstalling.")
            .font(.caption)
            .foregroundStyle(.secondary)
        }
        HStack {
          lifecycleButtons(.curationExport, canInstall: errors.isEmpty && !dirty)
          Spacer()
          Button(state.panel.configSaving ? "Saving…" : "Save Curation Export Config") {
            state.saveCurationConfig(state.panel.curationConfig)
          }
          .disabled(!state.canRunCommands || state.panel.configSaving || !errors.isEmpty)
        }
      }
      .padding(8)
    }
  }

  private var baselineSection: some View {
    let errors = state.panel.baselineConfig.validationErrors()
    let dirty =
      !state.panel.baselineConfigExists
      || state.panel.baselineConfig != state.panel.savedBaselineConfig
    return GroupBox("Play Count Baseline (play_count_baseline/config.json)") {
      VStack(alignment: .leading, spacing: 10) {
        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 8) {
          GridRow {
            Text("Max submission age (days):")
            unboundedIntField(
              value: $state.panel.baselineConfig.maxAgeDays,
              minimum: 1,
              label: "Max submission age in days")
          }
          GridRow {
            Text("Daily run time (local):")
            HStack {
              Stepper(
                String(format: "%02d h", state.panel.baselineConfig.hour),
                value: $state.panel.baselineConfig.hour, in: 0...23)
              Stepper(
                String(format: "%02d m", state.panel.baselineConfig.minute),
                value: $state.panel.baselineConfig.minute, in: 0...59)
            }
          }
        }

        validationIssues(errors)
        if dirty && errors.isEmpty {
          Text("Save changes before installing or reinstalling.")
            .font(.caption)
            .foregroundStyle(.secondary)
        }
        HStack {
          lifecycleButtons(.playCountBaseline, canInstall: errors.isEmpty && !dirty)
          Spacer()
          Button(state.panel.configSaving ? "Saving…" : "Save Play Count Baseline Config") {
            state.saveBaselineConfig(state.panel.baselineConfig)
          }
          .disabled(!state.canRunCommands || state.panel.configSaving || !errors.isEmpty)
        }
      }
      .padding(8)
    }
  }
}

extension ConfigEditorTab {
  @ViewBuilder func lifecycleButtons(_ target: LifecycleTarget, canInstall: Bool) -> some View {
    let busy = !state.canRunCommands || state.panel.lifecycleBusy
    HStack(spacing: 8) {
      Button("Install") { state.manageComponent(target, action: .install) }
        .disabled(busy || !canInstall)
      Button("Reinstall") { state.manageComponent(target, action: .reinstall) }
        .disabled(busy || !canInstall)
      Button("Uninstall") {
        let dialog = ConfirmDialog(
          title: "Uninstall \(target.title)?",
          text:
            "This removes the LaunchAgent for \(target.title). Your saved configuration and "
            + "data stay on disk.",
          action: "Uninstall",
          destructive: true)
        if MenuActions.confirm(dialog) {
          state.manageComponent(target, action: .uninstall)
        }
      }
      .disabled(busy)
    }
  }

  func unboundedIntField(value: Binding<Int>, minimum: Int, label: String) -> some View {
    HStack(spacing: 6) {
      TextField("", value: value, format: .number.grouping(.never))
        .textFieldStyle(.roundedBorder)
        .frame(width: 90)
        .accessibilityLabel(label)
      Stepper("", value: value, in: minimum...Int.max)
        .labelsHidden()
        .accessibilityLabel(label)
    }
  }

  @ViewBuilder func validationIssues(_ errors: [String]) -> some View {
    ForEach(errors, id: \.self) { issue in
      Text("• \(issue)").font(.caption).foregroundStyle(.orange)
    }
  }

  func configBanner(
    _ text: String, color: Color, onDismiss: @escaping @MainActor () -> Void
  ) -> some View {
    HStack {
      Text(text).font(.callout).foregroundStyle(color)
      Spacer()
      Button("Dismiss", action: onDismiss).buttonStyle(.link)
    }
  }

  func pickDirectory() -> String? {
    let panel = NSOpenPanel()
    panel.canChooseDirectories = true
    panel.canChooseFiles = false
    panel.allowsMultipleSelection = false
    return panel.runModal() == .OK ? panel.url?.path : nil
  }
}
