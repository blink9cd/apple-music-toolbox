// Workflows tab: one-click triggers for tag_refresh, library_audit, phone_audit,
// play_count_baseline, backup_check, curation_export, and album_stats.
//
// Excluded from coverage as a real-host seam: SwiftUI and NSOpenPanel/NSSavePanel wiring only.
import AppKit
import SwiftUI
import ToolboxCore

struct WorkflowsTab: View {
  @ObservedObject var state: AppState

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
    let drafts = state.panel.workflows
    return GroupBox("Tag Refresh (tag_refresh.py)") {
      VStack(alignment: .leading, spacing: 8) {
        Toggle("Whole library", isOn: $state.panel.workflows.tagWholeLibrary)
        if drafts.tagWholeLibrary {
          HStack {
            Toggle(
              "Custom batch size (--batch-size)",
              isOn: $state.panel.workflows.tagBatchSizeEnabled)
            if drafts.tagBatchSizeEnabled {
              TextField(
                "", value: $state.panel.workflows.tagBatchSize, format: .number.grouping(.never)
              )
              .textFieldStyle(.roundedBorder)
              .frame(width: 80)
              .accessibilityLabel("Tag refresh batch size")
              Stepper("", value: $state.panel.workflows.tagBatchSize, in: 1...Int.max)
                .labelsHidden()
                .accessibilityLabel("Tag refresh batch size")
            }
          }
        } else {
          pathListEditor(
            title: "Album folders (--album):",
            items: $state.panel.workflows.tagAlbums,
            draft: $state.panel.workflows.tagNewAlbum,
            placeholder: "Absolute album folder path",
            pickFolders: true)
          pathListEditor(
            title: "Track files (--track):",
            items: $state.panel.workflows.tagTracks,
            draft: $state.panel.workflows.tagNewTrack,
            placeholder: "Absolute MP3 file path",
            pickFolders: false)
          HStack {
            Text("Tracks list file:")
            TextField("Optional --tracks-from file", text: $state.panel.workflows.tagTracksFrom)
              .textFieldStyle(.roundedBorder)
            Button("Browse…") {
              if let file = WorkflowFilePickers.pickFile() {
                state.panel.workflows.tagTracksFrom = file
              }
            }
          }
          HStack {
            Text("Missing list:")
            TextField(
              "Optional --missing-list output (.txt)", text: $state.panel.workflows.tagMissingList
            )
            .textFieldStyle(.roundedBorder)
            Button("Save As…") {
              if let file = WorkflowFilePickers.pickSavePath(defaultName: "missing-tracks.txt") {
                state.panel.workflows.tagMissingList = file
              }
            }
          }
          HStack {
            Text("Remaining list:")
            TextField(
              "Optional --remaining-list output (.txt)",
              text: $state.panel.workflows.tagRemainingList
            )
            .textFieldStyle(.roundedBorder)
            Button("Save As…") {
              if let file = WorkflowFilePickers.pickSavePath(defaultName: "remaining-tracks.txt") {
                state.panel.workflows.tagRemainingList = file
              }
            }
          }
        }
        Toggle(
          "Dry run (preview without modifying Music.app)",
          isOn: $state.panel.workflows.tagDryRun)
        HStack {
          Spacer()
          Button(buttonTitle(.tagRefresh)) {
            let batch =
              drafts.tagWholeLibrary && drafts.tagBatchSizeEnabled
              ? max(1, drafts.tagBatchSize) : nil
            if let json = try? WorkflowArgsBuilder.tagRefresh(
              wholeLibrary: drafts.tagWholeLibrary,
              albums: drafts.tagAlbums,
              tracks: drafts.tagTracks,
              tracksFrom: drafts.tagTracksFrom,
              dryRun: drafts.tagDryRun,
              batchSize: batch,
              missingList: drafts.tagMissingList,
              remainingList: drafts.tagRemainingList)
            {
              state.runWorkflow(.tagRefresh, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || (!drafts.tagWholeLibrary && drafts.tagAlbums.isEmpty && drafts.tagTracks.isEmpty
                && drafts.tagTracksFrom.isEmpty)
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
          .accessibilityLabel("Remove \(path)")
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
    let drafts = state.panel.workflows
    return GroupBox("Library Audit (library_audit.py)") {
      VStack(alignment: .leading, spacing: 8) {
        HStack {
          Text("Library folder:")
          TextField("Absolute music library path", text: $state.panel.workflows.auditLibraryPath)
            .textFieldStyle(.roundedBorder)
          Button("Browse…") {
            if let dir = WorkflowFilePickers.pickDirectory() {
              state.panel.workflows.auditLibraryPath = dir
            }
          }
        }
        HStack {
          Picker("Format:", selection: $state.panel.workflows.auditFormat) {
            Text("Text").tag("text")
            Text("JSON").tag("json")
            Text("HTML").tag("html")
          }
          .pickerStyle(.segmented)
          .frame(maxWidth: 260)
          Toggle("Full audio decode (--decode)", isOn: $state.panel.workflows.auditDecode)
        }
        HStack {
          Text("Report file:")
          TextField(
            drafts.auditFormat == "html" ? "Required for HTML" : "Optional report output path",
            text: $state.panel.workflows.auditReportPath
          )
          .textFieldStyle(.roundedBorder)
          Button("Save As…") {
            let ext = WorkflowArgsBuilder.auditFileExtension(for: drafts.auditFormat)
            if let file = WorkflowFilePickers.pickSavePath(defaultName: "library-audit.\(ext)") {
              state.panel.workflows.auditReportPath = file
            }
          }
        }
        HStack {
          Spacer()
          Button(buttonTitle(.libraryAudit)) {
            if let json = try? WorkflowArgsBuilder.libraryAudit(
              library: drafts.auditLibraryPath,
              format: drafts.auditFormat,
              report: drafts.auditReportPath,
              decode: drafts.auditDecode)
            {
              state.runWorkflow(.libraryAudit, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || drafts.auditLibraryPath.isEmpty
              || (drafts.auditFormat == "html" && drafts.auditReportPath.isEmpty))
        }
        WorkflowOutputView(state: state, kind: .libraryAudit)
      }
      .padding(8)
    }
  }
}

extension WorkflowsTab {
  var phoneAuditCard: some View {
    let drafts = state.panel.workflows
    return GroupBox("Phone Audit (phone_audit.py)") {
      VStack(alignment: .leading, spacing: 8) {
        HStack {
          Picker("Format:", selection: $state.panel.workflows.phoneFormat) {
            Text("Text").tag("text")
            Text("JSON").tag("json")
            Text("HTML").tag("html")
          }
          .pickerStyle(.segmented)
          .frame(maxWidth: 260)
          TextField("Optional device UDID", text: $state.panel.workflows.phoneUDID)
            .textFieldStyle(.roundedBorder)
        }
        HStack {
          Text("Report file:")
          TextField(
            drafts.phoneFormat == "html" ? "Required for HTML" : "Optional report output path",
            text: $state.panel.workflows.phoneReportPath
          )
          .textFieldStyle(.roundedBorder)
          Button("Save As…") {
            let ext = WorkflowArgsBuilder.auditFileExtension(for: drafts.phoneFormat)
            if let file = WorkflowFilePickers.pickSavePath(defaultName: "phone-audit.\(ext)") {
              state.panel.workflows.phoneReportPath = file
            }
          }
        }
        HStack {
          Spacer()
          Button(buttonTitle(.phoneAudit)) {
            if let json = try? WorkflowArgsBuilder.phoneAudit(
              format: drafts.phoneFormat, report: drafts.phoneReportPath, udid: drafts.phoneUDID)
            {
              state.runWorkflow(.phoneAudit, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || (drafts.phoneFormat == "html" && drafts.phoneReportPath.isEmpty))
        }
        WorkflowOutputView(state: state, kind: .phoneAudit)
      }
      .padding(8)
    }
  }

  private var baselineCard: some View {
    let drafts = state.panel.workflows
    return GroupBox("Play Count Baseline (play_count_baseline.py)") {
      VStack(alignment: .leading, spacing: 8) {
        HStack {
          Text("Output file:")
          TextField(
            "New baseline JSON file (outside git)",
            text: $state.panel.workflows.baselineOutputPath
          )
          .textFieldStyle(.roundedBorder)
          Button("Save As…") {
            if let file = WorkflowFilePickers.pickSavePath(
              defaultName: "play-count-baseline.json")
            {
              state.panel.workflows.baselineOutputPath = file
            }
          }
        }
        Toggle(
          "Auto-import into listensmith store after export",
          isOn: $state.panel.workflows.baselineAutoImport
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
              output: drafts.baselineOutputPath,
              autoImport: drafts.baselineAutoImport && listensmithAvailable)
            {
              state.runWorkflow(.playCountBaseline, argsJSON: json)
            }
          }
          .disabled(
            !state.canRunCommands || state.panel.runningWorkflow != nil
              || drafts.baselineOutputPath.isEmpty)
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
