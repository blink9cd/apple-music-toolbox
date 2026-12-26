// The SwiftUI side's state: state.json read and drawn, FileWatch on state_file + watch_paths,
// 60-second MenubarClock tick, LaunchdOverrides refresh, Open Status Window, Refresh Now,
// Run Now kickstart actions, Open Scrobbler Log, and per-agent / Start at login switches.
//
// Excluded from coverage as a real-host seam: it wires files, processes, run-loop timers, and
// launchd overrides together. Pure logic lives in ToolboxCore; wiring is driven by
// ToolboxLiveSmokeTests over a scripted runner and temporary directory.
import AppKit
import Foundation
import MenubarKitCore
import MenubarKitViews
import ToolboxCore

/// Interactive window state grouped cleanly off the menu-bar properties.
public struct InteractiveState {
  public var selectedTab: ToolboxTab = .overview
  var refusedEntries: [RefusedEntry] = []
  var setAsideEntries: [RefusedEntry] = []
  var refusedDir = ""
  var refusedLoading = false
  var refusedError: String?
  var refusedMessage: String?
  var retryingEntries: Set<String> = []
  /// Whether plays are being set aside or put back.
  var movingRefused = false
  /// How many plays are set aside.
  var setAsideCount = 0
  /// The folder they are in, or nil until a list named it.
  var setAsideDir: String?
  var backupConfig = BackupCheckConfig()
  var backupConfigExists = false
  var curationConfig = CurationExportConfig()
  var curationConfigExists = false
  var baselineConfig = PlayCountBaselineConfig()
  var baselineConfigExists = false
  var scrobblerConfig = ScrobblerPortConfig()
  var scrobblerConfigExists = false
  var configLoading = false
  var configSaving = false
  var configError: String?
  var configMessage: String?
  var runningWorkflow: WorkflowKind?
  var workflowResults: [WorkflowKind: WorkflowResult] = [:]
  var workflowErrors: [WorkflowKind: String] = [:]
  var doctorReport: DoctorReport?
  var doctorLoading = false
  var doctorError: String?
  var lifecycleBusy = false
  var lifecycleMessage: String?
  var lifecycleError: String?
}

/// Host seams injected into `AppState` so tests never spawn real processes or quit the test host.
struct AppSeams {
  let runner: any CommandRunner
  let clock: any MenubarClock
  let uid: UInt32
  let today: @MainActor () -> Date
  let version: String
  let acknowledgments: any AcknowledgmentStore
  let openPath: @MainActor (String) -> Void
  let openURL: @MainActor (URL) -> Void
  let quit: @MainActor () -> Void
  let repairFallback: @MainActor () -> ToolboxSettings?

  init(
    runner: any CommandRunner,
    clock: any MenubarClock,
    uid: UInt32,
    today: @escaping @MainActor () -> Date,
    version: String,
    acknowledgments: any AcknowledgmentStore,
    openPath: @escaping @MainActor (String) -> Void,
    openURL: @escaping @MainActor (URL) -> Void,
    quit: @escaping @MainActor () -> Void,
    repairFallback: @escaping @MainActor () -> ToolboxSettings? = { nil }
  ) {
    self.runner = runner
    self.clock = clock
    self.uid = uid
    self.today = today
    self.version = version
    self.acknowledgments = acknowledgments
    self.openPath = openPath
    self.openURL = openURL
    self.quit = quit
    self.repairFallback = repairFallback
  }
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
  @Published var menu: ToolboxCore.Menu
  /// Whether `menubar.py --mode refresh` is currently running.
  @Published private(set) var refreshing = false
  /// Last `Refresh Now` failure line, kept until a refresh answers: a slow one proves nothing.
  @Published var refreshFailure: String?
  /// Whether the last refresh was only slow, so the last state still stands.
  @Published var refreshWasSlow = false
  /// Last `Open Status Window` refresh failure line, cleared on the next attempt.
  @Published var openStatusFailure: String?
  /// Whether the Settings disclosure is expanded.
  @Published var settingsOpen = false
  /// Action or switch identifiers whose command or read-back is currently running.
  @Published var pending: Set<String> = []
  /// Failure lines keyed by job label or switch identifier.
  @Published var failures: [String: String] = [:]
  /// Last-read launchd disabled override table.
  @Published var disabled: [String: Bool] = [:]
  /// `state.json` as last read, with how each answer in it stands.
  @Published private(set) var standing: StateStanding
  /// `not_installed` job identifiers hidden by the user.
  @Published var hiddenUninstalled: Set<String> = []
  /// Interactive five-tab window state.
  @Published public var panel = InteractiveState()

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

  let seams: AppSeams
  private var watches: [FileWatch] = []
  private var tick: (any Cancellable)?
  private var openStatusAfterRefresh = false
  /// Counts how long each probe, and the state file itself, has gone without an answer.
  private var stateWatch = StateWatch()
  /// Whether the last refresh that answered failed.
  var refreshFailed = false
  /// Whether a run ended while a refresh was under way, which may have read its files too
  /// early.
  private var refreshAgain = false
  /// Repair fallback resolved once at init so SwiftUI renders never do disk I/O or mutate `PATH`.
  private let cachedRepairFallback: ToolboxSettings?
  /// What the user has acknowledged, as the store keeps it.
  var acknowledgments: Acknowledgments
  /// The next question to launchd about each run being followed, by the job's label.
  var runTimers: [String: any Cancellable] = [:]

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
    cachedRepairFallback = loadedSettings == nil ? seams.repairFallback() : nil
    stateFilePath =
      loadedSettings?.stateFile
      ?? (fallbackDataDir as NSString).appendingPathComponent("state.json")
    statusHTMLPath =
      loadedSettings?.statusHTML
      ?? (fallbackDataDir as NSString).appendingPathComponent("status.html")
    scrobblerLogPath = loadedSettings?.scrobblerLog ?? fallbackScrobblerLog
    watchPaths = loadedSettings?.watchPaths ?? []
    let first = stateWatch.read(Self.load(stateFilePath), at: seams.clock.now)
    standing = first
    acknowledgments = seams.acknowledgments.load()
    // What the first read clears is dropped by the first `reload`, once launchd has said
    // which jobs are off.
    var input = Self.input(
      standing: first, disabled: [:], refresh: (isRunning: false, failed: false),
      canRunCommands: loadedSettings != nil, seams: seams)
    input.acknowledgments = acknowledgments
    menu = MenuModel.build(input)
  }

  /// Create and start the live application state reading from the user's home directory.
  public static func live() -> AppState {
    let home = FileManager.default.homeDirectoryForCurrentUser
    let settings = loadLiveSettings(home: home)
    // Resolve fallback once before `start()` so any `PATH` update runs before background threads.
    let startupRepairFallback: ToolboxSettings?
    if case .failure = settings {
      startupRepairFallback = loadRepairFallbackSettings(home: home)
    } else {
      startupRepairFallback = nil
    }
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
      acknowledgments: UserDefaultsAcknowledgmentStore(defaults: .standard),
      openPath: { MenuActions.open($0) },
      openURL: { NSWorkspace.shared.open($0) },
      quit: { MenuActions.quit() },
      repairFallback: { startupRepairFallback })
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
      // Collecting runs on its own short interval, not on staleness: a probe asked only once
      // an hour would be overdue at its first slow answer.
      if self.standing.snapshot?.isRefreshDue(now: self.seams.today()) ?? true {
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
    for timer in runTimers.values { timer.cancel() }
    runTimers = [:]
  }

  /// Called when the user opens the menu: reload local state, refresh launchd overrides, and
  /// trigger an immediate collector refresh.
  func menuOpened() {
    reload()
    refreshSwitches()
    refreshNow()
  }

  /// Re-read `state.json`, drop the acknowledgments it clears, and rebuild `menu`.
  func reload() {
    standing = stateWatch.read(Self.load(stateFilePath), at: seams.clock.now)
    let input = menuInput
    seams.acknowledgments.update(&acknowledgments) { $0.reconcile(with: input) }
    rebuildMenu()
  }

  private static func load(_ path: String) -> StateLoad<ToolboxState> {
    ToolboxState.read(LocalFileReader.read(path, limit: ToolboxState.sizeLimit))
  }

  /// Menu-bar dot/count state.
  public var bar: BarState { menu.bar }

  /// Accessibility label for the menu-bar item.
  public var barSpoken: String { menu.barSpoken }

  /// Whether commands and switches can execute.
  var canRunCommands: Bool { loaded != nil }

  /// Settings usable to invoke `--mode repair-settings`, even when `settings.json` failed to load.
  var repairCommandSettings: ToolboxSettings? {
    loaded ?? cachedRepairFallback
  }

  /// Whether `Repair settings.json` can invoke `--mode repair-settings`.
  var canRepairSettings: Bool { repairCommandSettings != nil }

  /// Whether the scrobbler error log currently exists on disk.
  var canOpenScrobblerLog: Bool { FileManager.default.fileExists(atPath: scrobblerLogPath) }

  /// Whether a given job LaunchAgent is switched on per launchd overrides.
  func isAgentOn(_ label: String) -> Bool {
    LaunchdOverrides.isOn(label, in: disabled)
  }

  /// Whether Start at login is switched on per launchd overrides.
  var loginOn: Bool { LaunchdOverrides.isOn(Self.loginID, in: disabled) }

  var loaded: ToolboxSettings? { try? settings.get() }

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

  /// Collect a run's result: now, or once the refresh under way has ended.
  func refreshAfterRun() {
    refreshAgain = refreshing
    runRefresh()
  }

  private func runRefresh() {
    guard let loaded, !refreshing else { return }
    refreshing = true
    reload()
    seams.runner.run(ToolboxCommands.refresh(loaded)) { [weak self] outcome in
      guard let self else { return }
      let shouldOpen = openStatusAfterRefresh
      openStatusAfterRefresh = false
      refreshing = false
      refreshWasSlow = ToolboxCommands.wasSlow(outcome)
      let failure =
        refreshWasSlow ? nil : ToolboxCommands.commandFailure(for: outcome)
      // A slow refresh says nothing about an earlier failure, which stays on show.
      if !refreshWasSlow {
        refreshFailed = failure != nil
        refreshFailure = shouldOpen ? nil : failure
      }
      if shouldOpen {
        openStatusFailure = refreshWasSlow ? ToolboxCommands.pageNotReadyNote : failure
      }
      reload()
      if shouldOpen, openStatusFailure == nil {
        seams.openPath(statusHTMLPath)
      }
      if refreshAgain {
        refreshAgain = false
        runRefresh()
      }
    }
  }
}
