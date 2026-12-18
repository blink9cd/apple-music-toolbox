// The SwiftUI side's state: state.json read and drawn, FileWatch on state_file + watch_paths,
// 60-second MenubarClock tick, LaunchdOverrides refresh, Open Status Window, Refresh Now,
// Run Now kickstart actions, Open Scrobbler Log, and per-agent / Start at login switches.
//
// Excluded from coverage as a real-host seam: it wires files, processes, run-loop timers, and
// launchd overrides together. Pure logic lives in ToolboxCore; wiring is driven by
// ToolboxLiveSmokeTests over a scripted runner and temporary directory.
import Foundation
import MenubarKitCore
import MenubarKitViews
import ToolboxCore

/// Reads one small regular file without following symlinks and under an explicit byte cap.
enum LocalFileReader {
  static let notRegularFile = "not a regular file"
  private static let chunkSize = 64 * 1024

  static func read(_ path: String, limit: Int) -> FileRead {
    let descriptor = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW)
    guard descriptor >= 0 else {
      return errno == ENOENT ? .missing : .failed(reason(errno))
    }
    defer { close(descriptor) }
    var info = stat()
    guard fstat(descriptor, &info) == 0 else { return .failed(reason(errno)) }
    guard info.st_mode & S_IFMT == S_IFREG else { return .failed(notRegularFile) }
    guard info.st_size <= limit else { return .tooLarge }
    return readAll(descriptor, limit: limit)
  }

  private static func readAll(_ descriptor: Int32, limit: Int) -> FileRead {
    var kept = Data()
    var buffer = [UInt8](repeating: 0, count: chunkSize)
    while true {
      let count = Darwin.read(descriptor, &buffer, buffer.count)
      if count < 0, errno == EINTR { continue }
      guard count >= 0 else { return .failed(reason(errno)) }
      guard count > 0 else { return .data(kept) }
      kept.append(contentsOf: buffer[0..<count])
      if kept.count > limit { return .tooLarge }
    }
  }

  private static func reason(_ code: Int32) -> String {
    String(cString: strerror(code))
  }
}

/// Host seams injected into `AppState` so tests never spawn real processes or quit the test host.
struct AppSeams {
  let runner: any CommandRunner
  let clock: any MenubarClock
  let uid: UInt32
  let today: @MainActor () -> Date
  let version: String
  let openPath: @MainActor (String) -> Void
  let quit: @MainActor () -> Void
}

/// Observable menu-bar state driving `MenuView` and `BarLabelImage`.
@MainActor
public final class AppState: ObservableObject {
  /// Minute tick interval for refreshing staleness and relative timestamps.
  static let tickSeconds: Double = 60
  /// Launchd label for the menu-bar app's own Start at login switch.
  static let loginID = ToolboxSettings.loginLabel

  /// Namespaced `pending` / `failures` key for a `Run Now` kickstart action.
  static func kickstartKey(_ label: String) -> String { "kickstart:\(label)" }
  /// Namespaced `pending` / `failures` key for a Settings toggle switch.
  static func switchKey(_ label: String) -> String { "switch:\(label)" }

  /// Derived menu model redrawn on every state, switch, or clock change.
  @Published private(set) var menu: ToolboxCore.Menu
  /// Whether `menubar.py --mode refresh` is currently running.
  @Published private(set) var refreshing = false
  /// Last `Refresh Now` failure line, cleared on the next attempt.
  @Published private(set) var refreshFailure: String?
  /// Last `Open Status Window` refresh failure line, cleared on the next attempt.
  @Published private(set) var openStatusFailure: String?
  /// Whether the Settings disclosure is expanded.
  @Published var settingsOpen = false
  /// Action or switch identifiers whose command or read-back is currently running.
  @Published private(set) var pending: Set<String> = []
  /// Failure lines keyed by job label or switch identifier.
  @Published private(set) var failures: [String: String] = [:]
  /// Last-read launchd disabled override table.
  @Published private(set) var disabled: [String: Bool] = [:]

  /// Parsed `settings.json` or the problem preventing it from loading.
  let settings: Result<ToolboxSettings, SettingsProblem>
  /// Path to `state.json`.
  let stateFilePath: String
  /// Path to `status.html`.
  let statusHTMLPath: String
  /// Path to the scrobbler error log.
  let scrobblerLogPath: String
  /// Upstream files watched alongside `state.json`.
  let watchPaths: [String]

  private let seams: AppSeams
  private var watches: [FileWatch] = []
  private var tick: (any Cancellable)?
  private var openStatusAfterRefresh = false

  /// Create state from parsed settings and injected seams, building the initial menu.
  init(
    settings: Result<ToolboxSettings, SettingsProblem>,
    fallbackDataDir: String,
    fallbackScrobblerLog: String,
    seams: AppSeams
  ) {
    self.settings = settings
    self.seams = seams
    let loadedSettings = try? settings.get()
    stateFilePath =
      loadedSettings?.stateFile
      ?? (fallbackDataDir as NSString).appendingPathComponent("state.json")
    statusHTMLPath =
      loadedSettings?.statusHTML
      ?? (fallbackDataDir as NSString).appendingPathComponent("status.html")
    scrobblerLogPath = loadedSettings?.scrobblerLog ?? fallbackScrobblerLog
    watchPaths = loadedSettings?.watchPaths ?? []
    menu = Self.buildMenu(
      stateFilePath: stateFilePath,
      disabled: [:],
      refreshing: false,
      canRunCommands: loadedSettings != nil,
      seams: seams)
  }

  /// Create and start the live application state reading from the user's home directory.
  public static func live() -> AppState {
    let home = FileManager.default.homeDirectoryForCurrentUser
    let settingsPath = home.appendingPathComponent(ToolboxSettings.settingsRelativePath).path
    let settings = ToolboxSettings.read(
      LocalFileReader.read(settingsPath, limit: ToolboxSettings.sizeLimit))
    let fallbackDataDir = home.appendingPathComponent(ToolboxSettings.defaultDataDirRelativePath)
      .path
    let fallbackScrobblerLog = home.appendingPathComponent(
      ToolboxSettings.defaultScrobblerLogRelativePath
    ).path
    let seams = AppSeams(
      runner: ProcessCommandRunner(),
      clock: RunLoopClock(),
      uid: getuid(),
      today: { Date() },
      version: bundleVersion(),
      openPath: { MenuActions.open($0) },
      quit: { MenuActions.quit() })
    let state = AppState(
      settings: settings,
      fallbackDataDir: fallbackDataDir,
      fallbackScrobblerLog: fallbackScrobblerLog,
      seams: seams)
    state.start()
    return state
  }

  static func bundleVersion(_ bundle: Bundle = .main) -> String {
    bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
  }

  /// Start watching `state_file` and `watch_paths`, arm the 60-second clock tick, and query
  /// launchd overrides plus an initial collector refresh.
  func start() {
    stop()
    let stateWatch = FileWatch(file: stateFilePath) { [weak self] in self?.reload() }
    stateWatch.start()
    var activeWatches = [stateWatch]
    var watchedFolders: Set<String> = [(stateFilePath as NSString).deletingLastPathComponent]
    for path in watchPaths {
      let folder = (path as NSString).deletingLastPathComponent
      guard watchedFolders.insert(folder).inserted else { continue }
      let watch = FileWatch(file: path) { [weak self] in self?.refreshNow() }
      watch.start()
      activeWatches.append(watch)
    }
    watches = activeWatches
    tick = seams.clock.repeating(every: Self.tickSeconds) { [weak self] in
      guard let self else { return }
      self.reload()
      if self.menu.isStale || !FileManager.default.fileExists(atPath: self.stateFilePath) {
        self.refreshNow()
      }
    }
    refreshSwitches()
    refreshNow()
  }

  /// Stop all file watches and cancel the clock tick.
  func stop() {
    for watch in watches { watch.stop() }
    watches = []
    tick?.cancel()
    tick = nil
  }

  /// Called when the user opens the menu: reload local state, refresh launchd overrides, and
  /// trigger an immediate collector refresh.
  func menuOpened() {
    reload()
    refreshSwitches()
    refreshNow()
  }

  /// Re-read `state.json` and rebuild `menu`.
  func reload() {
    menu = Self.buildMenu(
      stateFilePath: stateFilePath,
      disabled: disabled,
      refreshing: refreshing,
      canRunCommands: loaded != nil,
      seams: seams)
  }

  /// Menu-bar dot/count state.
  public var bar: BarState { menu.bar }

  /// Accessibility label for the menu-bar item.
  public var barSpoken: String { menu.barSpoken }

  /// Whether commands and switches can execute.
  var canRunCommands: Bool { loaded != nil }

  /// Whether the scrobbler error log currently exists on disk.
  var canOpenScrobblerLog: Bool { FileManager.default.fileExists(atPath: scrobblerLogPath) }

  /// Whether a given job LaunchAgent is switched on per launchd overrides.
  func isAgentOn(_ label: String) -> Bool {
    LaunchdOverrides.isOn(label, in: disabled)
  }

  /// Whether Start at login is switched on per launchd overrides.
  var loginOn: Bool { LaunchdOverrides.isOn(Self.loginID, in: disabled) }

  private var loaded: ToolboxSettings? { try? settings.get() }

  /// Open `status.html` in the in-app window, running `refresh` first if the file is absent.
  func openStatusWindow() {
    openStatusFailure = nil
    if FileManager.default.fileExists(atPath: statusHTMLPath) {
      seams.openPath(statusHTMLPath)
      return
    }
    guard loaded != nil else {
      openStatusFailure = "status page is missing and settings could not be loaded"
      return
    }
    openStatusAfterRefresh = true
    if !refreshing {
      runRefresh()
    }
  }

  /// Open the scrobbler error log in its default macOS app.
  func openScrobblerLog() {
    seams.openPath(scrobblerLogPath)
  }

  /// Run `menubar.py --mode refresh` to collect fresh state and regenerate `status.html`.
  func refreshNow() {
    runRefresh()
  }

  private func runRefresh() {
    guard let loaded, !refreshing else { return }
    refreshing = true
    refreshFailure = nil
    reload()
    seams.runner.run(ToolboxCommands.refresh(loaded)) { [weak self] outcome in
      guard let self else { return }
      let shouldOpen = openStatusAfterRefresh
      openStatusAfterRefresh = false
      refreshing = false
      let failure = ToolboxCommands.commandFailure(for: outcome)
      if shouldOpen {
        openStatusFailure = failure
      } else {
        refreshFailure = failure
      }
      reload()
      if shouldOpen, failure == nil {
        seams.openPath(statusHTMLPath)
      }
    }
  }

  /// Run an installed scheduled job immediately via `menubar.py --mode kickstart`.
  func kickstart(label: String) {
    let key = Self.kickstartKey(label)
    guard let loaded, !pending.contains(key) else { return }
    pending.insert(key)
    failures[key] = nil
    seams.runner.run(ToolboxCommands.kickstart(loaded, label: label)) { [weak self] outcome in
      guard let self else { return }
      pending.remove(key)
      failures[key] = ToolboxCommands.commandFailure(for: outcome)
      reload()
    }
  }

  /// Refresh launchd override state via `launchctl print-disabled`.
  func refreshSwitches(then finished: (@MainActor () -> Void)? = nil) {
    seams.runner.run(ToolboxCommands.printDisabled(uid: seams.uid)) { [weak self] outcome in
      if case .exited(code: 0, output: let output, errorTail: _) = outcome {
        self?.disabled = LaunchdOverrides.parse(output)
        self?.reload()
      }
      finished?()
    }
  }

  /// Switch a job's LaunchAgent on or off.
  func setAgent(label: String, on turnOn: Bool) {
    let key = Self.switchKey(label)
    guard let loaded, !pending.contains(key) else { return }
    performSwitch(key, ToolboxCommands.switchAgent(loaded, label: label, on: turnOn)) {}
  }

  /// Switch Start at login on or off, quitting after a successful disable.
  func setLogin(on turnOn: Bool) {
    let key = Self.switchKey(Self.loginID)
    guard let loaded, !pending.contains(key) else { return }
    performSwitch(key, ToolboxCommands.loginToggle(loaded, on: turnOn)) { [weak self] in
      if LoginToggle.quitsAfter(turningOn: turnOn) { self?.seams.quit() }
    }
  }

  private func performSwitch(
    _ id: String, _ command: Command, succeeded: @escaping @MainActor () -> Void
  ) {
    pending.insert(id)
    failures[id] = nil
    seams.runner.run(command) { [weak self] outcome in
      guard let self else { return }
      if let failure = ToolboxCommands.switchFailure(for: outcome) {
        failures[id] = failure
      } else {
        succeeded()
      }
      refreshSwitches { [weak self] in self?.pending.remove(id) }
    }
  }

  private static func buildMenu(
    stateFilePath: String,
    disabled: [String: Bool],
    refreshing: Bool,
    canRunCommands: Bool,
    seams: AppSeams
  ) -> ToolboxCore.Menu {
    let state = ToolboxState.read(
      LocalFileReader.read(stateFilePath, limit: ToolboxState.sizeLimit))
    return MenuModel.build(
      MenuInput(
        state: state,
        disabledLabels: disabled,
        now: seams.today(),
        calendar: .autoupdatingCurrent,
        version: seams.version,
        refreshing: refreshing,
        canRunCommands: canRunCommands))
  }
}
