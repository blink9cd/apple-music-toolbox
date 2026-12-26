import Foundation
import MenubarKitCore

/// Outcome of reading an optional JSON state file from disk.
public enum StateLoad<Value: Equatable & Sendable>: Equatable, Sendable {
  /// The file existed and decoded cleanly.
  case loaded(Value)
  /// The file does not exist yet.
  case missing
  /// The file exists but is oversized, unreadable, or malformed.
  case unreadable(String)
}

/// Parser for ISO 8601 UTC timestamps written by Python's `datetime.isoformat()`.
public enum ISOInstant {
  /// ISO 8601 style accepting fractional seconds.
  private static let fractional = Date.ISO8601FormatStyle(includingFractionalSeconds: true)

  /// Parse `text` as an ISO 8601 timestamp with timezone offset, with or without fractional
  /// seconds, returning nil if invalid.
  public static func instant(_ text: String) -> Date? {
    (try? Date(text, strategy: fractional)) ?? (try? Date(text, strategy: .iso8601))
  }
}

/// Decoded Runner status block inside `state.json`.
public struct RunnerSnapshot: Equatable, Sendable {
  /// Whether the Runner app bundle is installed.
  public let installed: Bool
  /// Whether the Runner app bundle passed its signing and readiness check.
  public let healthy: Bool
  /// One-line Runner health summary.
  public let summary: String
  /// Optional path to the Runner app bundle.
  public let appPath: String?
  /// Whether the Runner's probe gave no answer this time.
  public let slow: Bool
  /// When the answer shown was given, or nil when there has never been one.
  public let answeredAt: Date?
  /// Detailed reasons returned by `runner.py status --format json`.
  public let reasons: [String]
  /// Structured problem entries with stable causes.
  public let problems: [JobProblem]
  /// Whether some check gave no answer.
  public let unchecked: Bool
  /// Unchecked topic identifiers reported by the runner.
  public let uncheckedTopics: [String]

  /// Construct a Runner snapshot directly.
  public init(
    installed: Bool,
    healthy: Bool,
    summary: String,
    appPath: String?,
    slow: Bool = false,
    answeredAt: Date? = nil,
    reasons: [String] = [],
    problems: [JobProblem] = [],
    unchecked: Bool = false,
    uncheckedTopics: [String] = []
  ) {
    self.installed = installed
    self.healthy = healthy
    self.summary = summary
    self.appPath = appPath
    self.slow = slow
    self.answeredAt = answeredAt
    self.reasons = reasons
    self.problems = problems
    self.unchecked = unchecked
    self.uncheckedTopics = uncheckedTopics
  }
}

extension RunnerSnapshot: ProbeAnswer {
  /// Green when ready, otherwise orange; an app that is not installed is orange too, since
  /// the jobs need it.
  public var light: Light { healthy ? .good : .attention }
  /// The answer in a word.
  public var word: String {
    if !installed { return "Not installed" }
    return healthy ? "Healthy" : "Attention"
  }
}

/// Decoded contents of format-1 `state.json`.
public struct ToolboxState: Equatable, Sendable {
  /// Maximum bytes read from `state.json` (512 KiB).
  public static let sizeLimit = 512 * 1024
  /// The one state format version this build reads.
  public static let supportedFormat = 1
  /// The age in seconds past which `state.json` is stale. A tray that is collecting as it
  /// should counts this in time awake (`StateWatch`); one that cannot goes by the clock.
  public static let defaultMaxAgeSeconds: TimeInterval = defaultPatienceSeconds
  /// The age in seconds past which the tray collects again, well inside the stale age, so a
  /// slow probe is asked many times before it is overdue.
  public static let refreshIntervalSeconds: TimeInterval = 300

  /// The format number.
  public let format: Int
  /// When the collector generated this snapshot.
  public let generatedAt: Date
  /// Runner readiness summary.
  public let runner: RunnerSnapshot
  /// Ordered list of monitored jobs.
  public let jobs: [JobSnapshot]

  /// Construct a toolbox state snapshot directly.
  public init(format: Int, generatedAt: Date, runner: RunnerSnapshot, jobs: [JobSnapshot]) {
    self.format = format
    self.generatedAt = generatedAt
    self.runner = runner
    self.jobs = jobs
  }

  /// Whether this snapshot is older than `maxAgeSeconds` relative to `now`.
  public func isStale(
    now: Date, maxAgeSeconds: TimeInterval = ToolboxState.defaultMaxAgeSeconds
  ) -> Bool {
    now.timeIntervalSince(generatedAt) > maxAgeSeconds
  }

  /// Whether it is time to collect again.
  public func isRefreshDue(now: Date) -> Bool {
    isStale(now: now, maxAgeSeconds: Self.refreshIntervalSeconds)
  }

  /// Decode `read` into a `StateLoad<ToolboxState>`.
  public static func read(_ read: FileRead) -> StateLoad<ToolboxState> {
    switch read {
    case .missing:
      .missing
    case .tooLarge:
      .unreadable("state file too large")
    case .failed(let reason):
      .unreadable("state unreadable: \(reason)")
    case .data(let data):
      decode(data)
    }
  }

  private static func decode(_ data: Data) -> StateLoad<ToolboxState> {
    guard let raw = try? JSONDecoder().decode(RawToolboxState.self, from: data) else {
      return .unreadable("state file malformed")
    }
    guard raw.format == supportedFormat else {
      return .unreadable("state file format \(raw.format) is not supported")
    }
    guard let generatedAt = ISOInstant.instant(raw.generatedAt) else {
      return .unreadable("state file malformed")
    }
    guard let runner = raw.runner.snapshot(generatedAt: generatedAt) else {
      return .unreadable("state file malformed")
    }
    var jobs: [JobSnapshot] = []
    for rawJob in raw.jobs {
      guard let job = rawJob.snapshot(generatedAt: generatedAt) else {
        return .unreadable("state file malformed")
      }
      jobs.append(job)
    }
    return .loaded(
      ToolboxState(format: raw.format, generatedAt: generatedAt, runner: runner, jobs: jobs))
  }
}

private struct RawToolboxState: Decodable {
  let format: Int
  let generatedAt: String
  let runner: RawRunnerSnapshot
  let jobs: [RawJobSnapshot]

  private enum CodingKeys: String, CodingKey {
    case format, runner, jobs
    case generatedAt = "generated_at"
  }
}

private struct RawRunnerSnapshot: Decodable {
  let installed: Bool
  let healthy: Bool
  let summary: String
  let appPath: String?
  let slow: Bool?
  let answeredAt: String?
  let reasons: [String]?
  let problems: [RawJobProblem]?
  let unchecked: Bool?
  let uncheckedTopics: [String]?

  private enum CodingKeys: String, CodingKey {
    case installed, healthy, summary, slow, reasons, problems, unchecked
    case appPath = "app_path"
    case answeredAt = "answered_at"
    case uncheckedTopics = "unchecked_topics"
  }

  /// The snapshot, or nil when its time is malformed.
  func snapshot(generatedAt: Date) -> RunnerSnapshot? {
    let isSlow = slow ?? false
    guard let answered = answerDate(answeredAt, slow: isSlow, generatedAt: generatedAt) else {
      return nil
    }
    return RunnerSnapshot(
      installed: installed, healthy: healthy, summary: summary, appPath: appPath,
      slow: isSlow, answeredAt: answered, reasons: reasons ?? [],
      problems: (problems ?? []).compactMap(\.problem), unchecked: unchecked ?? false,
      uncheckedTopics: uncheckedTopics ?? [])
  }
}

/// When an entry's answer was given, as `parseOptionalDate` reports it. An entry with no date
/// that is not slow was answered by the refresh that wrote it; a file from before the date
/// was recorded has only those.
func answerDate(_ text: String?, slow: Bool, generatedAt: Date) -> Date?? {
  guard text == nil, !slow else { return parseOptionalDate(text) }
  return .some(generatedAt)
}

/// Parse an optional ISO 8601 string: `.some(nil)` when absent, `.some(date)` when valid,
/// `nil` when a non-nil string fails to parse.
func parseOptionalDate(_ text: String?) -> Date?? {
  guard let text else { return .some(nil) }
  guard let date = ISOInstant.instant(text) else { return nil }
  return .some(date)
}
