// Additional one-click workflow cards: ad-hoc backup_check, curation_export, and album_stats.
//
// Excluded from coverage as a real-host seam: SwiftUI layout wiring only.
import SwiftUI
import ToolboxCore

struct BackupCheckWorkflowCard: View {
  @ObservedObject var state: AppState
  @State private var useConfig = true
  @State private var customPath = ""
  @State private var maxBackupAgeDays = 7
  @State private var recordStatus = false
  @State private var format = "text"

  var body: some View {
    GroupBox("Backup Check (backup_check.py)") {
      VStack(alignment: .leading, spacing: 8) {
        Toggle("Use saved config.json (--use-config)", isOn: $useConfig)
        if !useConfig {
          HStack {
            Text("Folder:")
            TextField("Absolute watched folder path", text: $customPath)
              .textFieldStyle(.roundedBorder)
            Button("Browse…") {
              if let dir = WorkflowFilePickers.pickDirectory() { customPath = dir }
            }
          }
          HStack {
            Text("Max backup age (days, 0 = skip):")
            TextField("", value: $maxBackupAgeDays, format: .number.grouping(.never))
              .textFieldStyle(.roundedBorder)
              .frame(width: 80)
            Stepper("", value: $maxBackupAgeDays, in: 0...Int.max).labelsHidden()
          }
        }
        HStack {
          Picker("Format:", selection: $format) {
            Text("Text").tag("text")
            Text("JSON").tag("json")
          }
          .pickerStyle(.segmented)
          .frame(maxWidth: 180)
          Toggle("Record status.json", isOn: $recordStatus)
        }
        HStack {
          Spacer()
          Button(
            state.panel.runningWorkflow == .backupCheck ? "Running…" : "Run Backup Check"
          ) {
            let paths = useConfig || customPath.isEmpty ? [] : [customPath]
            if let json = try? WorkflowArgsBuilder.backupCheck(
              useConfig: useConfig,
              paths: paths,
              maxBackupAgeDays: maxBackupAgeDays,
              recordStatus: recordStatus,
              format: format)
            {
              state.runWorkflow(.backupCheck, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || (!useConfig && customPath.isEmpty))
        }
        WorkflowOutputView(state: state, kind: .backupCheck)
      }
      .padding(8)
    }
  }
}

struct CurationExportWorkflowCard: View {
  @ObservedObject var state: AppState
  @State private var useConfig = true
  @State private var outputDir = ""
  @State private var keep = 30
  @State private var ifRunning = true

  var body: some View {
    GroupBox("Curation Export (curation_export.py)") {
      VStack(alignment: .leading, spacing: 8) {
        Toggle("Use saved config.json (--use-config)", isOn: $useConfig)
        if !useConfig {
          HStack {
            Text("Output folder:")
            TextField("Absolute backup folder (outside git)", text: $outputDir)
              .textFieldStyle(.roundedBorder)
            Button("Browse…") {
              if let dir = WorkflowFilePickers.pickDirectory() { outputDir = dir }
            }
          }
          HStack {
            Text("Keep snapshots (0 = keep all):")
            TextField("", value: $keep, format: .number.grouping(.never))
              .textFieldStyle(.roundedBorder)
              .frame(width: 80)
            Stepper("", value: $keep, in: 0...Int.max).labelsHidden()
          }
        }
        Toggle("Skip quietly if Music.app is not running (--if-running)", isOn: $ifRunning)
        HStack {
          Spacer()
          Button(
            state.panel.runningWorkflow == .curationExport
              ? "Running…" : "Run Curation Export"
          ) {
            if let json = try? WorkflowArgsBuilder.curationExport(
              useConfig: useConfig,
              output: "",
              outputDir: outputDir,
              keep: keep,
              ifRunning: ifRunning)
            {
              state.runWorkflow(.curationExport, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || (!useConfig && outputDir.isEmpty))
        }
        WorkflowOutputView(state: state, kind: .curationExport)
      }
      .padding(8)
    }
  }
}

struct AlbumStatsWorkflowCard: View {
  @ObservedObject var state: AppState
  @State private var artist = ""
  @State private var album = ""
  @State private var useMinStars = false
  @State private var minStars = 4

  var body: some View {
    GroupBox("Album Stats (album_stats.py)") {
      VStack(alignment: .leading, spacing: 8) {
        HStack {
          Text("Album artist:")
          TextField("Exact album artist name", text: $artist).textFieldStyle(.roundedBorder)
        }
        HStack {
          Text("Album title:")
          TextField("Exact album title", text: $album).textFieldStyle(.roundedBorder)
        }
        HStack {
          Toggle("Filter by minimum user star rating", isOn: $useMinStars)
          if useMinStars {
            Stepper("\(minStars) star(s)", value: $minStars, in: 1...5)
          }
        }
        HStack {
          Spacer()
          Button(
            state.panel.runningWorkflow == .albumStats ? "Running…" : "Run Album Stats"
          ) {
            let stars = useMinStars ? minStars : nil
            if let json = try? WorkflowArgsBuilder.albumStats(
              artist: artist, album: album, favoriteMinStars: stars)
            {
              state.runWorkflow(.albumStats, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || artist.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
              || album.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        WorkflowOutputView(state: state, kind: .albumStats)
      }
      .padding(8)
    }
  }
}
