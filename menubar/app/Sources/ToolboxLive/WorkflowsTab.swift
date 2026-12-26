// Workflows tab: one-click triggers for tag_refresh, library_audit, phone_audit,
// play_count_baseline, backup_check, curation_export, and album_stats.
//
// Excluded from coverage as a real-host seam: SwiftUI and NSOpenPanel/NSSavePanel wiring only.
import AppKit
import SwiftUI
import ToolboxCore

struct WorkflowsTab: View {
  @ObservedObject var state: AppState

  @State private var tagWholeLibrary = true
  @State private var tagAlbums: [String] = []
  @State private var tagNewAlbum = ""
  @State private var tagTracks: [String] = []
  @State private var tagNewTrack = ""
  @State private var tagTracksFrom = ""
  @State private var tagBatchSizeEnabled = false
  @State private var tagBatchSize = 200
  @State private var tagMissingList = ""
  @State private var tagRemainingList = ""
  @State private var tagDryRun = true

  @State private var auditLibraryPath = ""
  @State private var auditFormat = "text"
  @State private var auditReportPath = ""
  @State private var auditDecode = false

  @State private var phoneFormat = "text"
  @State private var phoneReportPath = ""
  @State private var phoneUDID = ""

  @State private var baselineOutputPath = ""
  @State private var baselineAutoImport = false

  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 18) {
        Text("One-Click Workflows")
          .font(.title2.bold())
        tagRefreshCard
        libraryAuditCard
        phoneAuditCard
        baselineCard
        BackupCheckWorkflowCard(state: state)
        CurationExportWorkflowCard(state: state)
        AlbumStatsWorkflowCard(state: state)
      }
      .padding(20)
    }
  }

  private var tagRefreshCard: some View {
    GroupBox("Tag Refresh (tag_refresh.py)") {
      VStack(alignment: .leading, spacing: 8) {
        Toggle("Whole library", isOn: $tagWholeLibrary)
        if tagWholeLibrary {
          HStack {
            Toggle("Custom batch size (--batch-size)", isOn: $tagBatchSizeEnabled)
            if tagBatchSizeEnabled {
              TextField("", value: $tagBatchSize, format: .number.grouping(.never))
                .textFieldStyle(.roundedBorder)
                .frame(width: 80)
              Stepper("", value: $tagBatchSize, in: 1...Int.max).labelsHidden()
            }
          }
        } else {
          pathListEditor(
            title: "Album folders (--album):",
            items: $tagAlbums,
            draft: $tagNewAlbum,
            placeholder: "Absolute album folder path",
            pickFolders: true)
          pathListEditor(
            title: "Track files (--track):",
            items: $tagTracks,
            draft: $tagNewTrack,
            placeholder: "Absolute MP3 file path",
            pickFolders: false)
          HStack {
            Text("Tracks list file:")
            TextField("Optional --tracks-from file", text: $tagTracksFrom)
              .textFieldStyle(.roundedBorder)
            Button("Browse…") {
              if let file = WorkflowFilePickers.pickFile() { tagTracksFrom = file }
            }
          }
          HStack {
            Text("Missing list:")
            TextField("Optional --missing-list output (.txt)", text: $tagMissingList)
              .textFieldStyle(.roundedBorder)
            Button("Save As…") {
              if let file = WorkflowFilePickers.pickSavePath(defaultName: "missing-tracks.txt") {
                tagMissingList = file
              }
            }
          }
          HStack {
            Text("Remaining list:")
            TextField("Optional --remaining-list output (.txt)", text: $tagRemainingList)
              .textFieldStyle(.roundedBorder)
            Button("Save As…") {
              if let file = WorkflowFilePickers.pickSavePath(defaultName: "remaining-tracks.txt") {
                tagRemainingList = file
              }
            }
          }
        }
        Toggle("Dry run (preview without modifying Music.app)", isOn: $tagDryRun)
        HStack {
          Spacer()
          Button(buttonTitle(.tagRefresh)) {
            let batch = tagWholeLibrary && tagBatchSizeEnabled ? max(1, tagBatchSize) : nil
            if let json = try? WorkflowArgsBuilder.tagRefresh(
              wholeLibrary: tagWholeLibrary,
              albums: tagAlbums,
              tracks: tagTracks,
              tracksFrom: tagTracksFrom,
              dryRun: tagDryRun,
              batchSize: batch,
              missingList: tagMissingList,
              remainingList: tagRemainingList)
            {
              state.runWorkflow(.tagRefresh, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || (!tagWholeLibrary && tagAlbums.isEmpty && tagTracks.isEmpty
                && tagTracksFrom.isEmpty)
          )
        }
        WorkflowOutputView(state: state, kind: .tagRefresh)
      }
      .padding(8)
    }
  }

  private func pathListEditor(
    title: String,
    items: Binding<[String]>,
    draft: Binding<String>,
    placeholder: String,
    pickFolders: Bool
  ) -> some View {
    VStack(alignment: .leading, spacing: 4) {
      Text(title).font(.caption.bold())
      ForEach(Array(items.wrappedValue.enumerated()), id: \.offset) { index, path in
        HStack {
          Text(path).font(.caption.monospaced()).textSelection(.enabled)
          Spacer()
          Button(role: .destructive) {
            items.wrappedValue.remove(at: index)
          } label: {
            Image(systemName: "trash")
          }
          .buttonStyle(.borderless)
        }
      }
      HStack {
        TextField(placeholder, text: draft).textFieldStyle(.roundedBorder)
        Button("Browse…") {
          let picked =
            pickFolders ? WorkflowFilePickers.pickDirectory() : WorkflowFilePickers.pickFile()
          if let picked { draft.wrappedValue = picked }
        }
        Button("Add") {
          let trimmed = draft.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines)
          if !trimmed.isEmpty {
            items.wrappedValue.append(trimmed)
            draft.wrappedValue = ""
          }
        }
        .disabled(draft.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
      }
    }
  }

  private var libraryAuditCard: some View {
    GroupBox("Library Audit (library_audit.py)") {
      VStack(alignment: .leading, spacing: 8) {
        HStack {
          Text("Library folder:")
          TextField("Absolute music library path", text: $auditLibraryPath)
            .textFieldStyle(.roundedBorder)
          Button("Browse…") {
            if let dir = WorkflowFilePickers.pickDirectory() { auditLibraryPath = dir }
          }
        }
        HStack {
          Picker("Format:", selection: $auditFormat) {
            Text("Text").tag("text")
            Text("JSON").tag("json")
            Text("HTML").tag("html")
          }
          .pickerStyle(.segmented)
          .frame(maxWidth: 260)
          Toggle("Full audio decode (--decode)", isOn: $auditDecode)
        }
        HStack {
          Text("Report file:")
          TextField(
            auditFormat == "html" ? "Required for HTML" : "Optional report output path",
            text: $auditReportPath
          )
          .textFieldStyle(.roundedBorder)
          Button("Save As…") {
            let ext = WorkflowArgsBuilder.auditFileExtension(for: auditFormat)
            if let file = WorkflowFilePickers.pickSavePath(defaultName: "library-audit.\(ext)") {
              auditReportPath = file
            }
          }
        }
        HStack {
          Spacer()
          Button(buttonTitle(.libraryAudit)) {
            if let json = try? WorkflowArgsBuilder.libraryAudit(
              library: auditLibraryPath,
              format: auditFormat,
              report: auditReportPath,
              decode: auditDecode)
            {
              state.runWorkflow(.libraryAudit, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || auditLibraryPath.isEmpty
              || (auditFormat == "html" && auditReportPath.isEmpty))
        }
        WorkflowOutputView(state: state, kind: .libraryAudit)
      }
      .padding(8)
    }
  }
}

extension WorkflowsTab {
  var phoneAuditCard: some View {
    GroupBox("Phone Audit (phone_audit.py)") {
      VStack(alignment: .leading, spacing: 8) {
        HStack {
          Picker("Format:", selection: $phoneFormat) {
            Text("Text").tag("text")
            Text("JSON").tag("json")
            Text("HTML").tag("html")
          }
          .pickerStyle(.segmented)
          .frame(maxWidth: 260)
          TextField("Optional device UDID", text: $phoneUDID)
            .textFieldStyle(.roundedBorder)
        }
        HStack {
          Text("Report file:")
          TextField(
            phoneFormat == "html" ? "Required for HTML" : "Optional report output path",
            text: $phoneReportPath
          )
          .textFieldStyle(.roundedBorder)
          Button("Save As…") {
            let ext = WorkflowArgsBuilder.auditFileExtension(for: phoneFormat)
            if let file = WorkflowFilePickers.pickSavePath(defaultName: "phone-audit.\(ext)") {
              phoneReportPath = file
            }
          }
        }
        HStack {
          Spacer()
          Button(buttonTitle(.phoneAudit)) {
            if let json = try? WorkflowArgsBuilder.phoneAudit(
              format: phoneFormat, report: phoneReportPath, udid: phoneUDID)
            {
              state.runWorkflow(.phoneAudit, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || (phoneFormat == "html" && phoneReportPath.isEmpty))
        }
        WorkflowOutputView(state: state, kind: .phoneAudit)
      }
      .padding(8)
    }
  }

  private var baselineCard: some View {
    GroupBox("Play Count Baseline (play_count_baseline.py)") {
      VStack(alignment: .leading, spacing: 8) {
        HStack {
          Text("Output file:")
          TextField("New baseline JSON file (outside git)", text: $baselineOutputPath)
            .textFieldStyle(.roundedBorder)
          Button("Save As…") {
            if let file = WorkflowFilePickers.pickSavePath(
              defaultName: "play-count-baseline.json")
            {
              baselineOutputPath = file
            }
          }
        }
        Toggle(
          "Auto-import into listensmith store after export",
          isOn: $baselineAutoImport
        )
        .disabled(!listensmithAvailable)
        if !listensmithAvailable {
          Text(
            "Unavailable: install listensmith (or keep a sibling checkout) to enable auto-import."
          )
          .font(.caption)
          .foregroundStyle(.secondary)
        }
        HStack {
          Spacer()
          Button(buttonTitle(.playCountBaseline)) {
            if let json = try? WorkflowArgsBuilder.playCountBaseline(
              output: baselineOutputPath,
              autoImport: baselineAutoImport && listensmithAvailable)
            {
              state.runWorkflow(.playCountBaseline, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || baselineOutputPath.isEmpty)
        }
        WorkflowOutputView(state: state, kind: .playCountBaseline)
      }
      .padding(8)
    }
  }

  var listensmithAvailable: Bool {
    state.panel.doctorReport?.hasListensmith ?? false
  }

  func buttonTitle(_ kind: WorkflowKind) -> String {
    state.panel.runningWorkflow == kind ? "Running…" : "Run \(kind.title)"
  }
}
