// The menu window: TitleRow, JOBS section (3 HealthRow entries), actions (Open Status Window,
// Refresh Now, Run Now for installed scheduled jobs, Open Scrobbler Log), Settings disclosure,
// and Quit.
//
// Excluded from coverage as a real-host seam: SwiftUI layout wiring only.
import MenubarKitCore
import MenubarKitViews
import SwiftUI
import ToolboxCore

/// The menu-bar window content driven by `AppState`.
public struct MenuView: View {
  @ObservedObject var state: AppState

  /// Build the menu view bound to `state`.
  public init(state: AppState) {
    self.state = state
  }

  public var body: some View {
    MenuStack {
      TitleRow(title: state.menu.title, version: state.menu.version)
      MenuSection(
        header: "JOBS",
        isEmpty: state.menu.jobs.isEmpty,
        whenEmpty: .hide
      ) {
        ForEach(state.menu.jobs, id: \.id) { row in
          HealthRow(
            light: row.light,
            name: row.title,
            detail: row.detail,
            time: row.time,
            help: row.help)
        }
      }
      if let problem = state.menu.stateProblem {
        MenuGroup { NoteLine(text: problem) }
      }
      actions
      MenuGroup { settings }
      QuitGroup(title: "Quit")
    }
    .menuBarWindow()
    .onAppear { state.menuOpened() }
  }

  private var actions: some View {
    MenuGroup {
      MenuItem(
        title: "Open Status Window",
        symbol: "doc.text.magnifyingglass",
        shortcut: "o"
      ) { state.openStatusWindow() }
      if let failure = state.openStatusFailure { NoteLine(text: failure) }
      MenuItem(
        title: "Refresh Now",
        symbol: "arrow.clockwise",
        trailingText: state.refreshing ? "Refreshing…" : nil,
        closes: false,
        enabled: state.canRunCommands && !state.refreshing,
        shortcut: "r"
      ) { state.refreshNow() }
      if let failure = state.refreshFailure { NoteLine(text: failure) }
      ForEach(state.menu.installedScheduledJobs, id: \.id) { job in
        let key = AppState.kickstartKey(job.label)
        MenuItem(
          title: "Run \(job.title) Now",
          symbol: "play.fill",
          trailingText: state.pending.contains(key) ? "Running…" : nil,
          closes: false,
          enabled: state.canRunCommands && !state.pending.contains(key)
        ) { state.kickstart(label: job.label) }
        if let failure = state.failures[key] { NoteLine(text: failure) }
      }
      MenuItem(
        title: "Open Scrobbler Log",
        symbol: "doc.plaintext",
        enabled: state.canOpenScrobblerLog
      ) { state.openScrobblerLog() }
      if case .failure(let problem) = state.settings { NoteLine(text: problem.text) }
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
