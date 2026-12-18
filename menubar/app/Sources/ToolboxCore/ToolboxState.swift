import Foundation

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

/// Health verdict for one monitored job.
public enum JobVerdict: String, Decodable, Equatable, Sendable {
  /// Job is installed and healthy.
  case healthy
  /// Job is installed and needs attention.
  case attention
  /// Job is installed and failing or errored.
  case error
  /// Job is not installed on this machine.
  case notInstalled = "not_installed"
}

/// Execution kind for one monitored job.
public enum JobKind: String, Decodable, Equatable, Sendable {
  /// Always-on keep-alive LaunchAgent.
  case daemon
  /// Periodic scheduled LaunchAgent.
  case scheduled
}

/// Schedule description decoded from either a plain string or a structured time object.
public struct JobSchedule: Decodable, Equatable, Sendable {
  /// Human-readable schedule text, such as `"03:00"` or `"Daily at 03:00"`.
  public let summary: String

  /// Create a schedule from its summary text.
  public init(summary: String) {
    self.summary = summary
  }

  private enum CodingKeys: String, CodingKey {
    case hour, minute, time
  }

  /// Decode from a string, `{hour, minute}`, or `{time}`.
  public init(from decoder: any Decoder) throws {
    if let single = try? decoder.singleValueContainer(),
      let text = try? single.decode(String.self)
    {
      self.summary = text
      return
    }
    let container = try decoder.container(keyedBy: CodingKeys.self)
    if let hour = try container.decodeIfPresent(Int.self, forKey: .hour),
      let minute = try container.decodeIfPresent(Int.self, forKey: .minute)
    {
      self.summary = String(format: "%02d:%02d", hour, minute)
      return
    }
    if let time = try container.decodeIfPresent(String.self, forKey: .time) {
      self.summary = time
      return
    }
    throw DecodingError.dataCorrupted(
      DecodingError.Context(
        codingPath: decoder.codingPath, debugDescription: "unsupported schedule shape"))
  }
}

/// Decoded Runner status block inside `state.json`.
public struct RunnerSnapshot: Decodable, Equatable, Sendable {
  /// Whether the Runner app bundle is installed.
  public let installed: Bool
  /// Whether the Runner app bundle passed its signing and readiness check.
  public let healthy: Bool
  /// One-line Runner health summary.
  public let summary: String
  /// Optional path to the Runner app bundle.
  public let appPath: String?

  /// Construct a Runner snapshot directly.
  public init(installed: Bool, healthy: Bool, summary: String, appPath: String?) {
    self.installed = installed
    self.healthy = healthy
    self.summary = summary
    self.appPath = appPath
  }

  private enum CodingKeys: String, CodingKey {
    case installed, healthy, summary
    case appPath = "app_path"
  }
}

/// Decoded status entry for one toolbox job inside `state.json`.
public struct JobSnapshot: Equatable, Sendable {
  /// Stable job identifier (`scrobbler`, `curation_export`, `backup_check`).
  public let id: String
  /// Display title shown in the menu and settings.
  public let title: String
  /// LaunchAgent label for the job.
  public let label: String
  /// Execution kind (`daemon` or `scheduled`).
  public let kind: JobKind
  /// Whether the job's LaunchAgent is installed.
  public let installed: Bool
  /// Authoritative job verdict.
  public let verdict: JobVerdict
  /// One-line status summary.
  public let summary: String
  /// Detailed attention or error reasons.
  public let reasons: [String]
  /// Most recent activity timestamp, if recorded.
  public let lastActivityAt: Date?
  /// Optional schedule description for scheduled jobs.
  public let schedule: JobSchedule?
  /// Optional log file path for the job.
  public let logPath: String?

  /// Construct a job snapshot directly.
  public init(
    id: String,
    title: String,
    label: String,
    kind: JobKind,
    installed: Bool,
    verdict: JobVerdict,
    summary: String,
    reasons: [String],
    lastActivityAt: Date?,
    schedule: JobSchedule?,
    logPath: String?
  ) {
    self.id = id
    self.title = title
    self.label = label
    self.kind = kind
    self.installed = installed
    self.verdict = verdict
    self.summary = summary
    self.reasons = reasons
    self.lastActivityAt = lastActivityAt
    self.schedule = schedule
    self.logPath = logPath
  }
}

/// Decoded contents of format-1 `state.json`.
public struct ToolboxState: Equatable, Sendable {
  /// Maximum bytes read from `state.json` (512 KiB).
  public static let sizeLimit = 512 * 1024
  /// The one state format version this build reads.
  public static let supportedFormat = 1
  /// Default maximum age in seconds before `state.json` is considered stale.
  public static let defaultMaxAgeSeconds: TimeInterval = 300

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
    var decodedJobs: [JobSnapshot] = []
    for rawJob in raw.jobs {
      guard let lastActivityAt = parseOptionalDate(rawJob.lastActivityAt) else {
        return .unreadable("state file malformed")
      }
      decodedJobs.append(
        JobSnapshot(
          id: rawJob.id,
          title: rawJob.title,
          label: rawJob.label,
          kind: rawJob.kind,
          installed: rawJob.installed,
          verdict: rawJob.verdict,
          summary: rawJob.summary,
          reasons: rawJob.reasons,
          lastActivityAt: lastActivityAt,
          schedule: rawJob.schedule,
          logPath: rawJob.logPath))
    }
    return .loaded(
      ToolboxState(
        format: raw.format,
        generatedAt: generatedAt,
        runner: raw.runner,
        jobs: decodedJobs))
  }
}

private struct RawToolboxState: Decodable {
  let format: Int
  let generatedAt: String
  let runner: RunnerSnapshot
  let jobs: [RawJobSnapshot]

  private enum CodingKeys: String, CodingKey {
    case format, runner, jobs
    case generatedAt = "generated_at"
  }
}

private struct RawJobSnapshot: Decodable {
  let id: String
  let title: String
  let label: String
  let kind: JobKind
  let installed: Bool
  let verdict: JobVerdict
  let summary: String
  let reasons: [String]
  let lastActivityAt: String?
  let schedule: JobSchedule?
  let logPath: String?

  private enum CodingKeys: String, CodingKey {
    case id, title, label, kind, installed, verdict, summary, reasons, schedule
    case lastActivityAt = "last_activity_at"
    case logPath = "log_path"
  }
}

/// Parse an optional ISO 8601 string: `.some(nil)` when absent, `.some(date)` when valid,
/// `nil` when a non-nil string fails to parse.
private func parseOptionalDate(_ text: String?) -> Date?? {
  guard let text else { return .some(nil) }
  guard let date = ISOInstant.instant(text) else { return nil }
  return .some(date)
}
