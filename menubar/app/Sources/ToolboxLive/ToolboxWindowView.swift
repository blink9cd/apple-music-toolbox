// Native interactive SwiftUI window for Apple Music Toolbox: sidebar tabs for Overview,
// Scrobbler (telemetry + refused/), Config editing, one-click Workflows, and Doctor.
//
// Excluded from coverage as a real-host seam: SwiftUI layout wiring only.
import AppKit
import MenubarKitCore
import MenubarKitViews
import SwiftUI
import ToolboxCore

/// Window identifier constants for the native interactive Toolbox window.
public enum ToolboxWindow {
  /// SwiftUI `Window` scene identifier.
  public static let id = "apple-music-toolbox-window"
}

/// Interactive five-tab window hosted by `AppleMusicToolboxApp`.
public struct ToolboxWindowView: View {
  @ObservedObject var state: AppState

  public init(state: AppState) {
    self.state = state
  }

  public var body: some View {
    NavigationSplitView {
      List(ToolboxTab.allCases, selection: $state.panel.selectedTab) { tab in
        Label(tab.title, systemImage: tab.symbol)
          .tag(tab)
      }
      .navigationSplitViewColumnWidth(min: 170, ideal: 190, max: 230)
    } detail: {
      Group {
        switch state.panel.selectedTab {
        case .overview:
          OverviewTabView(state: state)
        case .scrobbler:
          ScrobblerRefusedTab(state: state)
        case .config:
          ConfigEditorTab(state: state)
        case .workflows:
          WorkflowsTab(state: state)
        case .doctor:
          DoctorTabView(state: state)
        }
      }
      .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
    .onAppear {
      state.reload()
      state.loadRefused()
      state.loadConfigs()
      state.loadDoctor()
    }
  }
}

private struct OverviewTabView: View {
  @ObservedObject var state: AppState

  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 16) {
        headerRow
        banners
        if let snapshot = state.standing.snapshot {
          if let runnerRow = state.menu.runner {
            runnerCard(runnerRow, snapshot: snapshot.runner)
          }
          ForEach(state.menu.jobs, id: \.id) { row in
            let snap = snapshot.jobs.first(where: { $0.id == row.id })
            jobCard(row, snapshot: snap)
          }
          if state.menu.hiddenCount > 0 {
            HStack {
              Text("\(state.menu.hiddenCount) uninstalled job(s) hidden.")
                .font(.caption)
                .foregroundStyle(.secondary)
              Button("Show Hidden") { state.showHiddenUninstalled() }
                .buttonStyle(.link)
            }
          }
        }
      }
      .padding(20)
    }
  }

  private var headerRow: some View {
    HStack {
      VStack(alignment: .leading, spacing: 4) {
        Text("Apple Music Toolbox")
          .font(.title2.bold())
        if let snapshot = state.standing.snapshot {
          let updated = snapshot.generatedAt.formatted(date: .abbreviated, time: .shortened)
          Text("Updated \(updated)")
            .font(.caption)
            .foregroundStyle(.secondary)
        } else {
          Text("State not yet loaded. Click Refresh to collect job health.")
            .font(.caption)
            .foregroundStyle(.secondary)
        }
      }
      Spacer()
      if state.menu.offersAcknowledgeAll {
        Button("Acknowledge All (\(state.menu.acknowledgeable))") { state.acknowledgeAll() }
      }
      Button("Open HTML Report") { state.openStatusWindow() }
      Button {
        state.refreshNow()
      } label: {
        Label(state.refreshing ? "Refreshing…" : "Refresh", systemImage: "arrow.clockwise")
      }
      .disabled(!state.canRunCommands || state.refreshing)
    }
  }

  @ViewBuilder private var banners: some View {
    if let failure = state.refreshFailure {
      bannerRow(failure, color: .red) { state.dismissRefreshFailure() }
    }
    if state.refreshWasSlow {
      bannerRow(ToolboxCommands.slowRefreshNote, color: .secondary) {
        state.dismissSlowRefreshNote()
      }
    }
    if let msg = state.panel.lifecycleMessage {
      bannerRow(msg, color: .green) { state.clearLifecycleMessage() }
    }
    if let err = state.panel.lifecycleError {
      bannerRow(err, color: .red) { state.clearLifecycleError() }
    }
  }

  private func runnerCard(_ row: JobRow, snapshot: RunnerSnapshot) -> some View {
    GroupBox("Signed Runner") {
      VStack(alignment: .leading, spacing: 6) {
        HStack {
          LightDot(light: row.light)
          VStack(alignment: .leading, spacing: 2) {
            Text(row.detail).font(.body)
            if let appPath = snapshot.appPath {
              Text(appPath).font(.caption).foregroundStyle(.secondary)
            }
          }
          Spacer()
          ackButtons(row)
          let primary: LifecycleAction = snapshot.installed ? .reinstall : .install
          Button(snapshot.installed ? "Reinstall" : "Install") {
            state.manageComponent(.runner, action: primary)
          }
          .disabled(!state.canRunCommands || state.panel.lifecycleBusy)
          if LifecycleAction.suggestsRetireLegacy(snapshot.reasons + [snapshot.summary]) {
            Button("Retire Legacy") { state.manageComponent(.runner, action: .retireLegacy) }
              .disabled(!state.canRunCommands || state.panel.lifecycleBusy)
          }
          if snapshot.installed {
            Button("Uninstall") {
              let dialog = ConfirmDialog(
                title: "Uninstall Signed Runner?",
                text:
                  "This removes Apple Music Toolbox Runner.app. Installed jobs that depend on it "
                  + "cannot run until it is reinstalled.",
                action: "Uninstall",
                destructive: true)
              if MenuActions.confirm(dialog) {
                state.manageComponent(.runner, action: .uninstall)
              }
            }
            .disabled(!state.canRunCommands || state.panel.lifecycleBusy)
          }
        }
        reasonLines(row)
      }
      .padding(4)
    }
  }

  private func jobCard(_ row: JobRow, snapshot: JobSnapshot?) -> some View {
    GroupBox(row.title) {
      VStack(alignment: .leading, spacing: 6) {
        HStack {
          badge(row)
          Text(row.detail).font(.body)
          Spacer()
          ackButtons(row)
          jobActionButtons(row, snapshot: snapshot)
        }
        failureRow(AppState.switchKey(row.label), color: .orange)
        if let snap = snapshot {
          failureRow(AppState.kickstartKey(snap.label), color: .secondary)
          if let schedule = snap.schedule {
            Text("Schedule: \(schedule.summary)").font(.caption).foregroundStyle(.secondary)
          }
          if snap.id == "scrobbler", let details = snap.details {
            scrobblerTelemetrySummary(details)
          }
        }
        reasonLines(row)
      }
      .padding(4)
    }
  }

  @ViewBuilder private func ackButtons(_ row: JobRow) -> some View {
    if !row.active.isEmpty {
      Button("Acknowledge") { state.acknowledge(row) }
    } else if row.isQuiet {
      Button("Undo") { state.undoAcknowledge(row) }
    }
  }

  @ViewBuilder private func failureRow(_ key: String, color: Color) -> some View {
    if let note = state.failures[key] {
      HStack {
        Text(note).font(.caption).foregroundStyle(color)
        Spacer()
        Button("Clear") { state.clearFailure(key) }.buttonStyle(.link)
      }
    }
  }

  @ViewBuilder private func jobActionButtons(_ row: JobRow, snapshot: JobSnapshot?) -> some View {
    if row.id == "scrobbler",
      LifecycleAction.suggestsRetireLegacy(
        snapshot.map { $0.reasons + [$0.summary] } ?? [row.detail])
    {
      Button("Retire Legacy") { state.manageComponent(.scrobbler, action: .retireLegacy) }
        .disabled(!state.canRunCommands || state.panel.lifecycleBusy)
    }
    if row.light == .off {
      Button("Turn On") { state.setAgent(label: row.label, on: true) }
        .disabled(!state.canRunCommands)
    } else if row.detail == "Not installed", let target = LifecycleTarget(rawValue: row.id) {
      Button("Install") { state.manageComponent(target, action: .install) }
        .disabled(!state.canRunCommands || state.panel.lifecycleBusy)
      Button("Hide") { state.hideUninstalled(row.id) }
    } else if let snap = snapshot, snap.kind == .scheduled && snap.installed {
      let key = AppState.kickstartKey(snap.label)
      Button(state.pending.contains(key) ? "Running…" : "Run Now") {
        state.kickstart(label: snap.label)
      }
      .disabled(!state.canRunCommands || state.pending.contains(key))
    }
  }

  @ViewBuilder private func scrobblerTelemetrySummary(_ details: JobDetails) -> some View {
    HStack(spacing: 12) {
      if let now = details.nowPlaying?.displayText {
        Text("Now: \(now)").font(.caption).foregroundStyle(.secondary)
      }
      if let backlog = details.queueBacklog {
        Text("Queue: \(backlog)").font(.caption).foregroundStyle(.secondary)
      }
      if let unrec = details.unrecordableCount, unrec > 0 {
        Text("Unrecordable: \(unrec)").font(.caption).foregroundStyle(.orange)
      }
      if let beat = details.heartbeatAt {
        Text("Heartbeat: \(beat)").font(.caption).foregroundStyle(.secondary)
      }
    }
  }

  @ViewBuilder private func reasonLines(_ row: JobRow) -> some View {
    if let help = row.help {
      let lines = help.split(whereSeparator: \.isNewline).map(String.init)
      ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
        HStack {
          Text("• \(line)").font(.caption).foregroundStyle(.orange)
          if let pane = SystemSettingsPane.recommended(for: line) {
            Spacer()
            Button(pane.buttonTitle) { state.openSystemSettings(pane) }.buttonStyle(.link)
          }
        }
      }
    }
  }

  private func badge(_ row: JobRow) -> some View {
    let color = badgeColor(row.light)
    return Text(badgeWord(row))
      .font(.caption.bold())
      .padding(.horizontal, 8)
      .padding(.vertical, 2)
      .background(color.opacity(0.18))
      .foregroundStyle(color)
      .clipShape(Capsule())
  }

  private func badgeWord(_ row: JobRow) -> String {
    switch row.light {
    case .good: "Healthy"
    case .attention: "Attention"
    case .failed: "Error"
    case .off: "Off"
    case .waiting: "Waiting"
    case .finding: "Finding"
    case .unknown: "Not installed"
    }
  }

  private func badgeColor(_ light: Light) -> Color {
    switch light {
    case .good: .green
    case .attention: .orange
    case .failed: .red
    case .unknown, .finding, .off, .waiting: .secondary
    }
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
