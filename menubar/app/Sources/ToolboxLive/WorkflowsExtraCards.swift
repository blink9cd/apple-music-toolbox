// Additional one-click workflow cards: ad-hoc backup_check, curation_export, and album_stats.
//
// Excluded from coverage as a real-host seam: SwiftUI layout wiring only.
import SwiftUI
import ToolboxCore

struct BackupCheckWorkflowCard: View {
  @ObservedObject var state: AppState

  var body: some View {
    let drafts = state.panel.workflows
    return GroupBox("Backup Check (backup_check.py)") {
      VStack(alignment: .leading, spacing: 8) {
        Toggle(
          "Use saved config.json (--use-config)", isOn: $state.panel.workflows.backupUseConfig)
        if !drafts.backupUseConfig {
          HStack {
            Text("Folder:")
            TextField("Absolute watched folder path", text: $state.panel.workflows.backupCustomPath)
              .textFieldStyle(.roundedBorder)
            Button("Browse…") {
              if let dir = WorkflowFilePickers.pickDirectory() {
                state.panel.workflows.backupCustomPath = dir
              }
            }
          }
          HStack {
            Text("Max backup age (days, 0 = skip):")
            TextField(
              "", value: $state.panel.workflows.backupMaxAgeDays, format: .number.grouping(.never)
            )
            .textFieldStyle(.roundedBorder)
            .frame(width: 80)
            .accessibilityLabel("Max backup age in days")
            Stepper("", value: $state.panel.workflows.backupMaxAgeDays, in: 0...Int.max)
              .labelsHidden()
              .accessibilityLabel("Max backup age in days")
          }
        }
        HStack {
          Picker("Format:", selection: $state.panel.workflows.backupFormat) {
            Text("Text").tag("text")
            Text("JSON").tag("json")
          }
          .pickerStyle(.segmented)
          .frame(maxWidth: 180)
          Toggle("Record status.json", isOn: $state.panel.workflows.backupRecordStatus)
        }
        HStack {
          Spacer()
          Button(
            state.panel.runningWorkflow == .backupCheck ? "Running…" : "Run Backup Check"
          ) {
            let paths =
              drafts.backupUseConfig || drafts.backupCustomPath.isEmpty
              ? [] : [drafts.backupCustomPath]
            if let json = try? WorkflowArgsBuilder.backupCheck(
              useConfig: drafts.backupUseConfig,
              paths: paths,
              maxBackupAgeDays: drafts.backupMaxAgeDays,
              recordStatus: drafts.backupRecordStatus,
              format: drafts.backupFormat)
            {
              state.runWorkflow(.backupCheck, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || (!drafts.backupUseConfig && drafts.backupCustomPath.isEmpty))
        }
        WorkflowOutputView(state: state, kind: .backupCheck)
      }
      .padding(8)
    }
  }
}

struct CurationExportWorkflowCard: View {
  @ObservedObject var state: AppState

  var body: some View {
    let drafts = state.panel.workflows
    return GroupBox("Curation Export (curation_export.py)") {
      VStack(alignment: .leading, spacing: 8) {
        Toggle(
          "Use saved config.json (--use-config)", isOn: $state.panel.workflows.curationUseConfig)
        if !drafts.curationUseConfig {
          HStack {
            Text("Output folder:")
            TextField(
              "Absolute backup folder (outside git)",
              text: $state.panel.workflows.curationOutputDir
            )
            .textFieldStyle(.roundedBorder)
            Button("Browse…") {
              if let dir = WorkflowFilePickers.pickDirectory() {
                state.panel.workflows.curationOutputDir = dir
              }
            }
          }
          HStack {
            Text("Keep snapshots (0 = keep all):")
            TextField(
              "", value: $state.panel.workflows.curationKeep, format: .number.grouping(.never)
            )
            .textFieldStyle(.roundedBorder)
            .frame(width: 80)
            .accessibilityLabel("Keep snapshots count")
            Stepper("", value: $state.panel.workflows.curationKeep, in: 0...Int.max)
              .labelsHidden()
              .accessibilityLabel("Keep snapshots count")
          }
        }
        Toggle(
          "Skip quietly if Music.app is not running (--if-running)",
          isOn: $state.panel.workflows.curationIfRunning)
        HStack {
          Spacer()
          Button(
            state.panel.runningWorkflow == .curationExport
              ? "Running…" : "Run Curation Export"
          ) {
            if let json = try? WorkflowArgsBuilder.curationExport(
              useConfig: drafts.curationUseConfig,
              output: "",
              outputDir: drafts.curationOutputDir,
              keep: drafts.curationKeep,
              ifRunning: drafts.curationIfRunning)
            {
              state.runWorkflow(.curationExport, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || (!drafts.curationUseConfig && drafts.curationOutputDir.isEmpty))
        }
        WorkflowOutputView(state: state, kind: .curationExport)
      }
      .padding(8)
    }
  }
}

struct AlbumStatsWorkflowCard: View {
  @ObservedObject var state: AppState

  var body: some View {
    let drafts = state.panel.workflows
    return GroupBox("Album Stats (album_stats.py)") {
      VStack(alignment: .leading, spacing: 8) {
        HStack {
          Text("Album artist:")
          TextField("Exact album artist name", text: $state.panel.workflows.albumStatsArtist)
            .textFieldStyle(.roundedBorder)
        }
        HStack {
          Text("Album title:")
          TextField("Exact album title", text: $state.panel.workflows.albumStatsAlbum)
            .textFieldStyle(.roundedBorder)
        }
        HStack {
          Toggle(
            "Filter by minimum user star rating",
            isOn: $state.panel.workflows.albumStatsUseMinStars)
          if drafts.albumStatsUseMinStars {
            Stepper(
              "\(drafts.albumStatsMinStars) star(s)",
              value: $state.panel.workflows.albumStatsMinStars, in: 1...5)
          }
        }
        HStack {
          Spacer()
          Button(
            state.panel.runningWorkflow == .albumStats ? "Running…" : "Run Album Stats"
          ) {
            let stars = drafts.albumStatsUseMinStars ? drafts.albumStatsMinStars : nil
            if let json = try? WorkflowArgsBuilder.albumStats(
              artist: drafts.albumStatsArtist,
              album: drafts.albumStatsAlbum,
              favoriteMinStars: stars)
            {
              state.runWorkflow(.albumStats, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || drafts.albumStatsArtist.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
              || drafts.albumStatsAlbum.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        WorkflowOutputView(state: state, kind: .albumStats)
      }
      .padding(8)
    }
  }
}
