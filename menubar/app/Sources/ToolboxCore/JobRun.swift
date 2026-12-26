import Foundation
import MenubarKitCore

/// Following a job that Run Now started, by what launchd says of it, until it ends.
///
/// launchd is asked, not the job's files: a run that dies early writes none.
public enum JobRun {
  /// How the last run of a job ended.
  public enum Ending: Equatable, Sendable {
    /// Exit code 0.
    case clean
    /// Another exit code.
    case exit(Int32)
    /// A signal, in launchd's words.
    case signal(String)
    /// launchd has never seen it exit.
    case neverRan
    /// launchd no longer knows the job.
    case notLoaded
    /// It is not running, and launchd does not say how it ended.
    case unknown
  }

  /// What one answer from launchd says of the job now.
  public enum Standing: Equatable, Sendable {
    /// Running, or about to.
    case running
    /// Not running.
    case ended(Ending)
    /// No answer, or one that does not say: never taken for an ending.
    case unclear
  }

  /// Seconds between two questions.
  public static let pollSeconds: Double = 3
  /// How long launchd may give no clear answer before the tray stops following the run.
  public static let unclearLimitSeconds: Double = 300
  /// Read when launchctl ran out of time at the start and no run was seen.
  public static let startUnconfirmed =
    "launchd was slow to answer, so it may not have started; try again if nothing changes"
  /// Read when launchd gave no clear answer for the whole limit.
  public static let lostTrack = "launchd did not say whether it ended; Refresh Now shows its result"

  /// The exit code of `launchctl print` for a job launchd does not know.
  private static let notLoadedExit: Int32 = 113
  private static let idleState = "not running"
  private static let neverExited = "(never exited)"

  /// `launchctl print gui/<uid>/<label>`: the job as launchd has it.
  public static func command(uid: UInt32, label: String) -> Command {
    Command(
      executable: "/bin/launchctl", arguments: ["print", "gui/\(uid)/\(label)"],
      timeoutSeconds: LaunchdOverrides.timeoutSeconds)
  }

  /// Read one answer. Any state but "not running" is a run under way.
  public static func standing(_ outcome: CommandOutcome) -> Standing {
    guard case .exited(let code, let output, errorTail: _) = outcome else { return .unclear }
    if code == notLoadedExit { return .ended(.notLoaded) }
    guard code == 0, let state = value(of: "state", in: output) else { return .unclear }
    return state == idleState ? .ended(ending(output)) : .running
  }

  private static func ending(_ output: Data) -> Ending {
    if let signal = value(of: "last terminating signal", in: output) { return .signal(signal) }
    guard let text = value(of: "last exit code", in: output) else { return .unknown }
    if text == neverExited { return .neverRan }
    // Some codes carry their name: "78: EX_CONFIG".
    guard let code = Int32(text.prefix { $0 != ":" }) else { return .unknown }
    return code == 0 ? .clean : .exit(code)
  }

  /// The value of the job's own `name`, one tab in; a nested block's sits deeper.
  private static func value(of name: String, in output: Data) -> String? {
    let start = "\t\(name) = "
    // A lossy decode: one bad byte elsewhere must not hide the state.
    // swiftlint:disable:next optional_data_string_conversion
    let text = String(decoding: output, as: UTF8.self)
    return text.split(whereSeparator: \.isNewline).first { $0.hasPrefix(start) }
      .map { String($0.dropFirst(start.count)) }
  }

  /// What to say of `ending` for the job named `job`, or nil when there is nothing to.
  ///
  /// `startConfirmed` is false when launchctl ran out of time and no run was seen since: the
  /// ending may then be an earlier run's, so nothing is said of it.
  public static func note(_ ending: Ending, job: String, startConfirmed: Bool) -> String? {
    if case .notLoaded = ending {
      return "Not loaded in launchd; switch it off and on in Settings"
    }
    guard startConfirmed else { return startUnconfirmed }
    switch ending {
    case .clean, .unknown, .notLoaded: return nil
    case .exit(let code):
      guard let words = meanings[job]?[code] else { return "Ended with exit code \(code)" }
      return "\(words) (exit code \(code))"
    case .signal(let name): return "Ended by a signal: \(name)"
    case .neverRan: return "It did not start; try again"
    }
  }

  /// Each tool's documented exit codes: neither job keeps a log to read a reason from.
  private static let meanings: [String: [Int32: String]] = [
    "backup_check": [
      1: "Ended with a problem found; its row says what",
      2: "Ended without a verdict; its row says why",
    ],
    "curation_export": [
      1: "Nothing exported: the library changed during the read, or part could not be read",
      2: "Could not start, or Music or the output folder could not be used",
    ],
    "play_count_baseline": [
      1: "Baseline refused: the library changed, could not be read, or the store rejected it",
      2: "Could not start, or Music or the baseline config could not be used",
    ],
  ]
}
