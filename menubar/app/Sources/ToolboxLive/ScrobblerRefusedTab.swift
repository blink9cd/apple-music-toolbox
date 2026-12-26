// Scrobbler tab: live telemetry from state.json plus refused/ and set-aside inspection,
// Open Folder, retry, set aside, and per-entry Put Back.
//
// Excluded from coverage as a real-host seam: SwiftUI layout wiring only.
import SwiftUI
import ToolboxCore

struct ScrobblerRefusedTab: View {
  @ObservedObject var state: AppState

  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 16) {
        headerRow
        if let scrobbler = state.standing.snapshot?.jobs.first(where: { $0.id == "scrobbler" }),
          let details = scrobbler.details
        {
          telemetryCard(details)
        }
        if let message = state.panel.refusedMessage {
          bannerRow(message, color: .green) { state.clearRefusedMessage() }
        }
        if let error = state.panel.refusedError {
          bannerRow(error, color: .red) { state.clearRefusedError() }
        }
        refusedSection
        if state.panel.setAsideCount > 0 || !state.panel.setAsideEntries.isEmpty {
          setAsideSection
        }
      }
      .padding(20)
    }
  }

  private var headerRow: some View {
    HStack {
      VStack(alignment: .leading, spacing: 4) {
        Text("Scrobbler & Refused Queue")
          .font(.title2.bold())
        if !state.panel.refusedDir.isEmpty {
          Text(state.panel.refusedDir)
            .font(.caption)
            .foregroundStyle(.secondary)
            .textSelection(.enabled)
        }
      }
      Spacer()
      Button("Open Folder") { state.openRefusedFolder() }
        .disabled(state.panel.refusedDir.isEmpty)
      Button("Open Log") { state.openScrobblerLog() }
        .disabled(!state.canOpenScrobblerLog)
      Button {
        state.loadRefused()
      } label: {
        Label(
          state.panel.refusedLoading ? "Loading…" : "Refresh",
          systemImage: "arrow.clockwise")
      }
      .disabled(!state.canRunCommands || state.panel.refusedLoading)
      Button {
        state.retryRefused(entry: nil)
      } label: {
        Label("Retry All", systemImage: "arrow.uturn.backward.circle")
      }
      .disabled(
        !state.canRunCommands
          || state.panel.refusedEntries.isEmpty
          || state.panel.retryingEntries.contains(AppState.retryAllKey))
      Button {
        state.setAsideRefused(entry: nil)
      } label: {
        Label("Set Aside All", systemImage: "tray.and.arrow.down")
      }
      .help("Move every refused play out of the count. Nothing is deleted.")
      .disabled(
        !state.canRunCommands || state.panel.refusedEntries.isEmpty
          || state.panel.movingRefused)
    }
  }

  private func telemetryCard(_ details: JobDetails) -> some View {
    GroupBox("Live Telemetry") {
      VStack(alignment: .leading, spacing: 6) {
        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 4) {
          GridRow {
            Text("Now playing:").foregroundStyle(.secondary)
            Text(details.nowPlaying?.displayText ?? "None")
          }
          GridRow {
            Text("Music / Playing:").foregroundStyle(.secondary)
            Text("\(boolWord(details.musicRunning)) / \(boolWord(details.playing))")
          }
          GridRow {
            Text("Queue backlog:").foregroundStyle(.secondary)
            Text(details.queueBacklog.map(String.init) ?? "-")
          }
          GridRow {
            Text("Unrecordable:").foregroundStyle(.secondary)
            Text(details.unrecordableCount.map(String.init) ?? "-")
          }
          GridRow {
            Text("Heartbeat at:").foregroundStyle(.secondary)
            Text(details.heartbeatAt ?? "-")
          }
          GridRow {
            Text("Last sent at:").foregroundStyle(.secondary)
            Text(details.lastSentAt ?? "-")
          }
          if let err = details.lastSendError {
            GridRow {
              Text("Last send error:").foregroundStyle(.secondary)
              Text(err).foregroundStyle(.orange)
            }
          }
        }
        .font(.caption)
        if details.automationDenied == true || details.automationAskedAt != nil {
          automationBanner(details)
        }
      }
      .padding(6)
    }
  }

  private func automationBanner(_ details: JobDetails) -> some View {
    HStack {
      Text(
        details.automationDenied == true
          ? "Automation permission for Music is denied."
          : "Waiting for Automation permission response."
      )
      .font(.caption)
      .foregroundStyle(.orange)
      Spacer()
      Button(SystemSettingsPane.automation.buttonTitle) {
        state.openSystemSettings(.automation)
      }
    }
  }

  @ViewBuilder private var refusedSection: some View {
    if state.panel.refusedEntries.isEmpty {
      GroupBox {
        HStack {
          Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
          Text("No refused scrobble entries found.").foregroundStyle(.secondary)
          Spacer()
        }
        .padding(8)
      }
    } else {
      ForEach(state.panel.refusedEntries) { entry in
        entryCard(entry, isSetAside: false)
      }
    }
  }

  private var setAsideSection: some View {
    VStack(alignment: .leading, spacing: 8) {
      HStack {
        Text(RefusedMove.count(state.panel.setAsideCount))
          .font(.callout).foregroundStyle(.secondary)
        Spacer()
        Button("Open Folder") { state.openSetAsideFolder() }
          .disabled(state.panel.setAsideDir == nil)
        Button("Put Back All") { state.putBackRefused(entry: nil) }
          .disabled(!state.canRunCommands || state.panel.movingRefused)
      }
      ForEach(state.panel.setAsideEntries) { entry in
        entryCard(entry, isSetAside: true)
      }
    }
  }

  private func entryCard(_ entry: RefusedEntry, isSetAside: Bool) -> some View {
    GroupBox {
      VStack(alignment: .leading, spacing: 6) {
        HStack(alignment: .top) {
          VStack(alignment: .leading, spacing: 2) {
            Text(entry.displayTitle).font(.headline)
            if !entry.releaseName.isEmpty {
              Text(entry.releaseName).font(.subheadline).foregroundStyle(.secondary)
            }
            if let listened = entry.listenedAt {
              let stamp = Date(timeIntervalSince1970: TimeInterval(listened))
                .formatted(date: .abbreviated, time: .shortened)
              Text("Listened: \(stamp)").font(.caption).foregroundStyle(.secondary)
            }
            Text("\(entry.filename) • \(entry.sizeBytes) bytes")
              .font(.caption.monospaced())
              .foregroundStyle(.secondary)
              .textSelection(.enabled)
          }
          Spacer()
          if isSetAside {
            Button("Put Back") { state.putBackRefused(entry: entry.filename) }
              .disabled(!state.canRunCommands || state.panel.movingRefused)
          } else {
            let retrying = state.panel.retryingEntries.contains(entry.filename)
            Button(retrying ? "Retrying…" : "Retry") {
              state.retryRefused(entry: entry.filename)
            }
            .disabled(!state.canRunCommands || retrying || state.panel.movingRefused)
            Button("Set Aside") { state.setAsideRefused(entry: entry.filename) }
              .disabled(!state.canRunCommands || retrying || state.panel.movingRefused)
          }
        }
        if !entry.findings.isEmpty {
          Divider()
          ForEach(entry.findings, id: \.self) { finding in
            Text("• \(finding)")
              .font(.caption)
              .foregroundStyle(.orange)
              .textSelection(.enabled)
          }
        }
      }
      .padding(4)
    }
  }

  private func boolWord(_ value: Bool?) -> String {
    guard let value else { return "-" }
    return value ? "Yes" : "No"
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
}
