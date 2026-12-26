import Foundation
import MenubarKitCore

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

/// Currently playing track metadata reported by the scrobbler daemon.
public struct NowPlaying: Decodable, Equatable, Sendable {
  /// Artist name, if reported.
  public let artistName: String?
  /// Track title, if reported.
  public let trackName: String?
  /// Album or release title, if reported.
  public let releaseName: String?

  public init(artistName: String? = nil, trackName: String? = nil, releaseName: String? = nil) {
    self.artistName = artistName
    self.trackName = trackName
    self.releaseName = releaseName
  }

  /// Decode each field leniently so a mistyped entry never discards `state.json`.
  public init(from decoder: any Decoder) throws {
    guard let container = try? decoder.container(keyedBy: CodingKeys.self) else {
      self.init()
      return
    }
    self.init(
      artistName: container.decodeLossy(String.self, forKey: .artistName),
      trackName: container.decodeLossy(String.self, forKey: .trackName),
      releaseName: container.decodeLossy(String.self, forKey: .releaseName))
  }

  /// Concise single-line label, or nil when all fields are empty.
  public var displayText: String? {
    let head = [artistName, trackName].compactMap { val -> String? in
      guard let val, !val.isEmpty else { return nil }
      return val
    }.joined(separator: " - ")
    guard !head.isEmpty else { return nil }
    if let releaseName, !releaseName.isEmpty { return "\(head) (\(releaseName))" }
    return head
  }

  private enum CodingKeys: String, CodingKey {
    case artistName = "artist_name"
    case trackName = "track_name"
    case releaseName = "release_name"
  }
}

extension KeyedDecodingContainer {
  /// Return the decoded optional value, or `nil` when absent or mistyped.
  fileprivate func decodeLossy<T: Decodable>(_ type: T.Type, forKey key: Key) -> T? {
    (try? decodeIfPresent(type, forKey: key)) ?? nil
  }
}

/// Optional per-job live telemetry decoded from `state.json`'s `details` object.
public struct JobDetails: Decodable, Equatable, Sendable {
  public let nowPlaying: NowPlaying?
  public let musicRunning: Bool?
  public let playing: Bool?
  public let queueBacklog: Int?
  public let refusedCount: Int?
  public let unrecordableCount: Int?
  public let heartbeatAt: String?
  public let startedAt: String?
  public let oldestQueuedAt: String?
  public let lastQueuedAt: String?
  public let lastSentAt: String?
  public let lastSendError: String?
  public let automationDenied: Bool?
  public let automationAskedAt: String?

  public init(
    nowPlaying: NowPlaying? = nil,
    musicRunning: Bool? = nil,
    playing: Bool? = nil,
    queueBacklog: Int? = nil,
    refusedCount: Int? = nil,
    unrecordableCount: Int? = nil,
    heartbeatAt: String? = nil,
    startedAt: String? = nil,
    oldestQueuedAt: String? = nil,
    lastQueuedAt: String? = nil,
    lastSentAt: String? = nil,
    lastSendError: String? = nil,
    automationDenied: Bool? = nil,
    automationAskedAt: String? = nil
  ) {
    self.nowPlaying = nowPlaying
    self.musicRunning = musicRunning
    self.playing = playing
    self.queueBacklog = queueBacklog
    self.refusedCount = refusedCount
    self.unrecordableCount = unrecordableCount
    self.heartbeatAt = heartbeatAt
    self.startedAt = startedAt
    self.oldestQueuedAt = oldestQueuedAt
    self.lastQueuedAt = lastQueuedAt
    self.lastSentAt = lastSentAt
    self.lastSendError = lastSendError
    self.automationDenied = automationDenied
    self.automationAskedAt = automationAskedAt
  }

  /// Decode each field leniently so a mistyped telemetry value never discards `state.json`.
  public init(from decoder: any Decoder) throws {
    guard let container = try? decoder.container(keyedBy: CodingKeys.self) else {
      self.init()
      return
    }
    self.init(
      nowPlaying: container.decodeLossy(NowPlaying.self, forKey: .nowPlaying),
      musicRunning: container.decodeLossy(Bool.self, forKey: .musicRunning),
      playing: container.decodeLossy(Bool.self, forKey: .playing),
      queueBacklog: container.decodeLossy(Int.self, forKey: .queueBacklog),
      refusedCount: container.decodeLossy(Int.self, forKey: .refusedCount),
      unrecordableCount: container.decodeLossy(Int.self, forKey: .unrecordableCount),
      heartbeatAt: container.decodeLossy(String.self, forKey: .heartbeatAt),
      startedAt: container.decodeLossy(String.self, forKey: .startedAt),
      oldestQueuedAt: container.decodeLossy(String.self, forKey: .oldestQueuedAt),
      lastQueuedAt: container.decodeLossy(String.self, forKey: .lastQueuedAt),
      lastSentAt: container.decodeLossy(String.self, forKey: .lastSentAt),
      lastSendError: container.decodeLossy(String.self, forKey: .lastSendError),
      automationDenied: container.decodeLossy(Bool.self, forKey: .automationDenied),
      automationAskedAt: container.decodeLossy(String.self, forKey: .automationAskedAt))
  }

  private enum CodingKeys: String, CodingKey {
    case playing
    case nowPlaying = "now_playing"
    case musicRunning = "music_running"
    case queueBacklog = "queue_backlog"
    case refusedCount = "refused_count"
    case unrecordableCount = "unrecordable_count"
    case heartbeatAt = "heartbeat_at"
    case startedAt = "started_at"
    case oldestQueuedAt = "oldest_queued_at"
    case lastQueuedAt = "last_queued_at"
    case lastSentAt = "last_sent_at"
    case lastSendError = "last_send_error"
    case automationDenied = "automation_denied"
    case automationAskedAt = "automation_asked_at"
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
  /// Whether the job's probe gave no answer this time.
  public let slow: Bool
  /// When the answer shown was given, or nil when there has never been one.
  public let answeredAt: Date?
  /// What is wrong, each problem with what names its failure; empty when the collector knew
  /// no more than `reasons` says.
  public let problems: [JobProblem]
  /// Whether some check gave no answer, so a problem not named here may still stand.
  public let unchecked: Bool
  /// The topics nothing was learned about: a problem whose cause starts with one may still
  /// stand.
  public let uncheckedTopics: [String]
  /// Optional live telemetry decoded from the job's `details` block.
  public let details: JobDetails?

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
    logPath: String?,
    slow: Bool = false,
    answeredAt: Date? = nil,
    problems: [JobProblem] = [],
    unchecked: Bool = false,
    uncheckedTopics: [String] = [],
    details: JobDetails? = nil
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
    self.slow = slow
    self.answeredAt = answeredAt
    self.problems = problems
    self.unchecked = unchecked
    self.uncheckedTopics = uncheckedTopics
    self.details = details
  }

  /// Whether the job is on this machine. A slow job that has never answered is, though its
  /// verdict says otherwise: the collector writes one that an older tray can read.
  public var isPresent: Bool { installed && (slow || verdict != .notInstalled) }
}

extension JobSnapshot: ProbeAnswer {
  /// The verdict's light.
  public var light: Light {
    switch verdict {
    case .healthy: .good
    case .attention: .attention
    case .error: .failed
    case .notInstalled: .unknown
    }
  }

  /// The verdict in a word or two.
  public var word: String {
    switch verdict {
    case .healthy: "Healthy"
    case .attention: "Attention"
    case .error: "Error"
    case .notInstalled: "Not installed"
    }
  }
}

/// A job's entry as `state.json` words it.
struct RawJobSnapshot: Decodable {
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
  let slow: Bool?
  let answeredAt: String?
  let problems: [RawJobProblem]?
  let unchecked: Bool?
  let uncheckedTopics: [String]?
  let details: JobDetails?

  private enum CodingKeys: String, CodingKey {
    case id, title, label, kind, installed, verdict, summary, reasons, schedule, slow
    case problems, unchecked, details
    case uncheckedTopics = "unchecked_topics"
    case lastActivityAt = "last_activity_at"
    case logPath = "log_path"
    case answeredAt = "answered_at"
  }

  /// The snapshot, or nil when one of its times is malformed.
  func snapshot(generatedAt: Date) -> JobSnapshot? {
    let isSlow = slow ?? false
    guard let lastActivity = parseOptionalDate(lastActivityAt),
      let answered = answerDate(answeredAt, slow: isSlow, generatedAt: generatedAt)
    else { return nil }
    return JobSnapshot(
      id: id, title: title, label: label, kind: kind, installed: installed, verdict: verdict,
      summary: summary, reasons: reasons, lastActivityAt: lastActivity, schedule: schedule,
      logPath: logPath, slow: isSlow, answeredAt: answered,
      problems: (problems ?? []).compactMap(\.problem), unchecked: unchecked ?? false,
      uncheckedTopics: uncheckedTopics ?? [], details: details)
  }
}

/// One problem of a job's entry.
struct RawJobProblem: Decodable {
  let text: String
  let verdict: String
  let cause: String?
  let causes: Set<String>?

  /// The problem, or nil when its verdict is no problem this build knows.
  var problem: JobProblem? {
    switch JobVerdict(rawValue: verdict) {
    case .attention: named(.attention)
    case .error: named(.failed)
    case .healthy, .notInstalled, .none: nil
    }
  }

  private func named(_ light: Light) -> JobProblem {
    JobProblem(text: text, light: light, cause: cause, causes: causes ?? [])
  }
}
