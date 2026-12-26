import Foundation
import MenubarKitCore
import ToolboxCore

@testable import ToolboxLive

/// Scripted command runner that records commands and delivers outcomes on demand.
@MainActor
final class ScriptedRunner: CommandRunner {
  private(set) var commands: [Command] = []
  private var owed: [@MainActor @Sendable (CommandOutcome) -> Void] = []

  func run(_ command: Command, done: @escaping @MainActor @Sendable (CommandOutcome) -> Void) {
    commands.append(command)
    owed.append(done)
  }

  func answer(_ outcome: CommandOutcome) {
    owed.removeFirst()(outcome)
  }

  static func success(_ text: String = "") -> CommandOutcome {
    .exited(code: 0, output: Data(text.utf8), errorTail: "")
  }
}

/// No-op timer handle for tests.
@MainActor
final class NoTimer: Cancellable {
  private(set) var canceled = false
  func cancel() { canceled = true }
}

/// Clock whose repeating timer can be triggered manually by tests.
@MainActor
final class ManualClock: MenubarClock {
  var now: Double = 0
  private var callbacks: [@MainActor () -> Void] = []
  private var waiting: [(timer: NoTimer, body: @MainActor () -> Void)] = []

  func repeating(every seconds: Double, _ body: @escaping @MainActor () -> Void)
    -> any Cancellable
  {
    callbacks.append(body)
    return NoTimer()
  }

  func once(after seconds: Double, _ body: @escaping @MainActor () -> Void) -> any Cancellable {
    let timer = NoTimer()
    waiting.append((timer, body))
    return timer
  }

  /// Fire every one-shot timer set so far and not canceled; how many there were.
  @discardableResult
  func fireOnce() -> Int {
    let due = waiting.filter { !$0.timer.canceled }
    waiting = []
    for timer in due { timer.body() }
    return due.count
  }

  func fireRepeating() {
    for callback in callbacks { callback() }
  }
}

/// Acknowledgments kept in memory, through the form a real store keeps.
@MainActor
final class MemoryAcknowledgments: AcknowledgmentStore {
  private var kept = Acknowledgments().stored
  func load() -> Acknowledgments { Acknowledgments(stored: kept) }
  func save(_ acknowledgments: Acknowledgments) { kept = acknowledgments.stored }
}

/// Recorder for opened paths, URLs, and quit calls.
@MainActor
final class HostRecorder {
  var openedPaths: [String] = []
  var openedURLs: [URL] = []
  var quitCount = 0
}

let testUID: UInt32 = 4242
/// The wall clock every harness reads: 2026-12-13T16:00:00Z.
let fixedNow = Date(timeIntervalSince1970: 1_797_177_600)  // 2026-12-13T16:00:00Z
let testVersion = "0.1.0"

/// Isolated temporary directory cleaned up when the test ends.
struct Scratch: ~Copyable {
  let folder: URL

  init() throws {
    folder = FileManager.default.temporaryDirectory
      .appendingPathComponent("amt-tray-\(UUID().uuidString)", isDirectory: true)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
  }

  deinit {
    try? FileManager.default.removeItem(at: folder)
  }

  var stateFilePath: String { folder.appendingPathComponent("state.json").path }
  var statusHTMLPath: String { folder.appendingPathComponent("status.html").path }
  var scrobblerLogPath: String { folder.appendingPathComponent("err.log").path }
  var watchFilePath: String { folder.appendingPathComponent("watched.json").path }

  func write(_ text: String, to path: String) throws {
    try Data(text.utf8).write(to: URL(fileURLWithPath: path), options: .atomic)
  }

  func settings() -> ToolboxSettings {
    ToolboxSettings(
      format: 1,
      python: "/usr/bin/false",
      menubarScript: folder.appendingPathComponent("menubar.py").path,
      stateFile: stateFilePath,
      statusHTML: statusHTMLPath,
      scrobblerLog: scrobblerLogPath,
      watchPaths: [watchFilePath])
  }
}

/// Bundled test doubles for an `AppState` smoke test.
@MainActor
struct StateHarness {
  let state: AppState
  let runner: ScriptedRunner
  let clock: ManualClock
  let recorder: HostRecorder
  let acknowledgments: MemoryAcknowledgments
}

@MainActor
func makeState(
  _ scratch: borrowing Scratch,
  settings: Result<ToolboxSettings, SettingsProblem>,
  acknowledgments: MemoryAcknowledgments = MemoryAcknowledgments(),
  repairFallback: @escaping @MainActor () -> ToolboxSettings? = { nil }
) -> StateHarness {
  let runner = ScriptedRunner()
  let clock = ManualClock()
  let recorder = HostRecorder()
  let seams = AppSeams(
    runner: runner,
    clock: clock,
    uid: testUID,
    today: { fixedNow },
    version: testVersion,
    acknowledgments: acknowledgments,
    openPath: { recorder.openedPaths.append($0) },
    openURL: { recorder.openedURLs.append($0) },
    quit: { recorder.quitCount += 1 },
    repairFallback: repairFallback)
  let state = AppState(
    settings: settings,
    fallbackDataDir: scratch.folder.path,
    fallbackScrobblerLog: scratch.scrobblerLogPath,
    seams: seams)
  return StateHarness(
    state: state, runner: runner, clock: clock, recorder: recorder,
    acknowledgments: acknowledgments)
}
