// The menu window: TitleRow, RUNNER section, JOBS section (a ProblemRow per job,
// acknowledged in place), actions (Open Toolbox Window, Open Status Window, Refresh Now,
// Run Now for installed scheduled jobs, Open Scrobbler Log), Settings disclosure, and Quit.
//
// Excluded from coverage as a real-host seam: SwiftUI layout wiring only.
import AppKit
import MenubarKitCore
import MenubarKitViews
import SwiftUI
import ToolboxCore

/// The menu-bar window content driven by `AppState`.
public struct MenuView: View {
  @Environment(\.openWindow) private var openWindow
  @ObservedObject var state: AppState

  /// Build the menu view bound to `state`.
  public init(state: AppState) {
    self.state = state
  }

  public var body: some View {
    MenuStack {
      TitleRow(title: state.menu.title, version: state.menu.version)
      if let runnerRow = state.menu.runner {
        MenuSection(header: "RUNNER", isEmpty: false, whenEmpty: .hide) {
          ProblemRow(
            light: runnerRow.light,
            name: runnerRow.title,
            detail: runnerRow.detail,
            time: runnerRow.time,
            help: runnerRow.help,
            control: control(runnerRow))
          if runnerRow.light != .good {
            let act: LifecycleAction =
              state.standing.snapshot?.runner.installed != true ? .install : .reinstall
            MenuItem(
              title: act == .install ? "Install Runner" : "Reinstall Runner",
              symbol: "arrow.down.circle",
              closes: false,
              enabled: state.canRunCommands && !state.panel.lifecycleBusy
            ) { state.manageComponent(.runner, action: act) }
          }
          if runnerMentionsLegacy(runnerRow) {
            MenuItem(
              title: "Retire Legacy Runner",
              symbol: "trash",
              closes: false,
              enabled: state.canRunCommands && !state.panel.lifecycleBusy
            ) { state.manageComponent(.runner, action: .retireLegacy) }
          }
        }
      }
      MenuSection(
        header: "JOBS",
        isEmpty: state.menu.jobs.isEmpty && state.menu.hiddenCount == 0,
        whenEmpty: .hide
      ) {
        CappedRows(state.menu.jobs, id: \.id, light: \.light, quiet: \.isQuiet) { row in
          ProblemRow(
            light: row.light,
            name: row.title,
            detail: row.detail,
            time: row.time,
            help: row.help,
            control: control(row))
          if row.detail == "Not installed", let target = LifecycleTarget(rawValue: row.id) {
            HStack(spacing: 8) {
              Button("Install") { state.manageComponent(target, action: .install) }
                .disabled(!state.canRunCommands || state.panel.lifecycleBusy)
                .buttonStyle(.link)
              Button("Hide") { state.hideUninstalled(row.id) }
                .buttonStyle(.link)
            }
            .padding(.leading, 22)
          }
          if row.id == "scrobbler" && scrobblerMentionsLegacy(row) {
            Button("Retire Legacy") { state.manageComponent(.scrobbler, action: .retireLegacy) }
              .disabled(!state.canRunCommands || state.panel.lifecycleBusy)
              .buttonStyle(.link)
              .padding(.leading, 22)
          }
        }
        if state.menu.hiddenCount > 0 {
          MenuItem(
            title: "Show \(state.menu.hiddenCount) Hidden",
            symbol: "eye",
            closes: false
          ) { state.showHiddenUninstalled() }
        }
        AcknowledgeAllItem(
          offered: state.menu.offersAcknowledgeAll, count: state.menu.acknowledgeable
        ) { state.acknowledgeAll() }
      }
      if let problem = state.menu.stateProblem {
        MenuGroup {
          dismissableNote(problem, label: "Retry") { state.refreshNow() }
        }
      }
      actions
      MenuGroup { settings }
      QuitGroup(title: "Quit")
    }
    .menuBarWindow()
    .onAppear { state.menuOpened() }
  }

  /// The row's button: Acknowledge while anything on it needs a look, Undo once nothing does.
  private func control(_ row: JobRow) -> AcknowledgeControl {
    if !row.active.isEmpty { return .acknowledge { state.acknowledge(row) } }
    return row.isQuiet ? .undo { state.undoAcknowledge(row) } : .none
  }

  private func runnerMentionsLegacy(_ row: JobRow) -> Bool {
    if let runner = state.standing.snapshot?.runner {
      return LifecycleAction.suggestsRetireLegacy(runner.reasons + [runner.summary])
    }
    return rowMentionsLegacy(row)
  }

  private func scrobblerMentionsLegacy(_ row: JobRow) -> Bool {
    if let snap = state.standing.snapshot?.jobs.first(where: { $0.id == "scrobbler" }) {
      return LifecycleAction.suggestsRetireLegacy(snap.reasons + [snap.summary])
    }
    return rowMentionsLegacy(row)
  }

  private func rowMentionsLegacy(_ row: JobRow) -> Bool {
    let lines = [row.detail] + (row.help?.split(whereSeparator: \.isNewline).map(String.init) ?? [])
    return LifecycleAction.suggestsRetireLegacy(lines)
  }

  private func dismissableNote(
    _ text: String, label: String = "Dismiss", action: @escaping @MainActor () -> Void
  ) -> some View {
    HStack(spacing: 0) {
      NoteLine(text: text)
      Spacer(minLength: 4)
      Button(label, action: action)
        .buttonStyle(.link)
        .font(.caption)
    }
    .padding(.trailing, 6)
  }

  private var actions: some View {
    MenuGroup {
      MenuItem(
        title: "Open Toolbox Window",
        symbol: "macwindow",
        shortcut: "o"
      ) {
        openWindow(id: ToolboxWindow.id)
        NSApp.activate()
      }
      MenuItem(
        title: "Open HTML Status Report",
        symbol: "doc.text.magnifyingglass"
      ) { state.openStatusWindow() }
      if let failure = state.openStatusFailure {
        dismissableNote(failure) { state.dismissOpenStatusFailure() }
      }
      MenuItem(
        title: "Refresh Now",
        symbol: "arrow.clockwise",
        trailingText: state.refreshing ? "Refreshing…" : nil,
        closes: false,
        enabled: state.canRunCommands && !state.refreshing,
        shortcut: "r"
      ) { state.refreshNow() }
      if let failure = state.refreshFailure {
        dismissableNote(failure) { state.dismissRefreshFailure() }
      }
      if state.refreshWasSlow {
        dismissableNote(ToolboxCommands.slowRefreshNote) { state.dismissSlowRefreshNote() }
      }
      ForEach(state.menu.installedScheduledJobs, id: \.id) { job in
        let key = AppState.kickstartKey(job.label)
        MenuItem(
          title: "Run \(job.title) Now",
          symbol: "play.fill",
          trailingText: state.pending.contains(key) ? "Running…" : nil,
          closes: false,
          enabled: state.canRunCommands && !state.pending.contains(key)
        ) { state.kickstart(label: job.label) }
        if let failure = state.failures[key] {
          HStack(spacing: 0) {
            NoteLine(text: failure)
            Spacer(minLength: 0)
            AcknowledgeButton(name: "Run \(job.title) Now") { state.clearFailure(key) }
          }
          .padding(.trailing, 6)
        }
      }
      MenuItem(
        title: "Open Scrobbler Log",
        symbol: "doc.plaintext",
        enabled: state.canOpenScrobblerLog
      ) { state.openScrobblerLog() }
      if case .failure(let problem) = state.settings {
        dismissableNote(problem.text, label: "Open Folder") { state.openSettingsFolder() }
      }
    }
  }

  @ViewBuilder private var settings: some View {
    MenuItem(
      title: "Settings",
      symbol: "gearshape",
      disclosure: state.settingsOpen,
      closes: false,
      shortcut: ","
    ) { state.settingsOpen.toggle() }
    if state.settingsOpen { SettingsView(state: state) }
  }
}
