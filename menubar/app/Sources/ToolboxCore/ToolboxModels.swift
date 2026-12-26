import Foundation

/// Interactive tabs hosted inside the Apple Music Toolbox window.
public enum ToolboxTab: String, CaseIterable, Identifiable, Sendable {
  case overview
  case scrobbler
  case config
  case workflows
  case doctor

  /// Stable identifier for SwiftUI selection.
  public var id: String { rawValue }

  /// Human-readable sidebar label.
  public var title: String {
    switch self {
    case .overview: "Overview"
    case .scrobbler: "Scrobbler"
    case .config: "Config"
    case .workflows: "Workflows"
    case .doctor: "Doctor"
    }
  }

  /// SF Symbol name for the tab.
  public var symbol: String {
    switch self {
    case .overview: "square.grid.2x2"
    case .scrobbler: "waveform.path.ecg"
    case .config: "slider.horizontal.3"
    case .workflows: "play.rectangle"
    case .doctor: "stethoscope"
    }
  }
}

/// One refused scrobbler record returned by `menubar.py --mode refused-list`.
public struct RefusedEntry: Decodable, Equatable, Identifiable, Sendable {
  public let filename: String
  public let sizeBytes: Int
  public let listenedAt: Int?
  public let artistName: String
  public let trackName: String
  public let releaseName: String
  public let findings: [String]

  public var id: String { filename }

  /// Concise display title combining artist and track, falling back to `filename`.
  public var displayTitle: String {
    let parts = [artistName, trackName].filter { !$0.isEmpty }
    return parts.isEmpty ? filename : parts.joined(separator: " - ")
  }

  public init(
    filename: String,
    sizeBytes: Int,
    listenedAt: Int?,
    artistName: String,
    trackName: String,
    releaseName: String,
    findings: [String]
  ) {
    self.filename = filename
    self.sizeBytes = sizeBytes
    self.listenedAt = listenedAt
    self.artistName = artistName
    self.trackName = trackName
    self.releaseName = releaseName
    self.findings = findings
  }

  private enum CodingKeys: String, CodingKey {
    case filename, findings
    case sizeBytes = "size_bytes"
    case listenedAt = "listened_at"
    case artistName = "artist_name"
    case trackName = "track_name"
    case releaseName = "release_name"
  }
}

/// Response from `menubar.py --mode refused-list`.
public struct RefusedListResponse: Decodable, Equatable, Sendable {
  public let refusedDir: String
  public let entries: [RefusedEntry]
  /// How many plays are set aside, or nil from a tool that cannot set any aside.
  public let setAsideCount: Int?
  /// The folder those plays are in, or nil from a tool that names none.
  public let setAsideDir: String?
  /// Detailed metadata for each play currently set aside, if provided by the backend.
  public let setAsideEntries: [RefusedEntry]?

  private enum CodingKeys: String, CodingKey {
    case entries
    case setAsideCount = "set_aside_count"
    case setAsideDir = "set_aside_dir"
    case setAsideEntries = "set_aside_entries"
    case refusedDir = "refused_dir"
  }
}

/// One failed entry from `menubar.py --mode refused-retry`.
public struct RefusedRetryFailure: Decodable, Equatable, Sendable {
  public let filename: String
  public let error: String

  public init(filename: String, error: String) {
    self.filename = filename
    self.error = error
  }
}

/// Response from `menubar.py --mode refused-retry`.
public struct RefusedRetryResponse: Decodable, Equatable, Sendable {
  public let retried: [String]
  public let failed: [RefusedRetryFailure]
}

/// Editable configuration targets supported by `menubar.py --mode config-get|config-set`.
public enum ConfigTarget: String, CaseIterable, Identifiable, Sendable {
  case backupCheck = "backup_check"
  case curationExport = "curation_export"
  case playCountBaseline = "play_count_baseline"
  case scrobbler

  public var id: String { rawValue }
}

/// Editable settings for `backup_check/config.json`.
public struct BackupCheckConfig: Codable, Equatable, Sendable {
  public var paths: [String]
  public var maxBackupAgeDays: Int
  public var maxStatusAgeDays: Int
  public var hour: Int
  public var minute: Int

  public init(
    paths: [String] = [],
    maxBackupAgeDays: Int = 7,
    maxStatusAgeDays: Int = 2,
    hour: Int = 7,
    minute: Int = 30
  ) {
    self.paths = paths
    self.maxBackupAgeDays = maxBackupAgeDays
    self.maxStatusAgeDays = maxStatusAgeDays
    self.hour = hour
    self.minute = minute
  }

  private enum CodingKeys: String, CodingKey {
    case paths, hour, minute
    case maxBackupAgeDays = "max_backup_age_days"
    case maxStatusAgeDays = "max_status_age_days"
  }

  /// Validate fields before saving, returning human-readable issues (empty when valid).
  public func validationErrors() -> [String] {
    var errors: [String] = []
    if paths.isEmpty {
      errors.append("Add at least one watched directory.")
    }
    for path in paths {
      if path.hasPrefix("-") {
        errors.append("Watched path must not start with '-'.")
      } else if !path.hasPrefix("/") {
        errors.append("Watched path must be absolute: \(path)")
      } else if containsControlChar(path) {
        errors.append("Watched path contains control characters.")
      }
    }
    if maxBackupAgeDays < 0 { errors.append("Max backup age must be 0 or greater.") }
    if maxStatusAgeDays < 1 { errors.append("Max status age must be 1 or greater.") }
    if !(0...23).contains(hour) { errors.append("Hour must be between 0 and 23.") }
    if !(0...59).contains(minute) { errors.append("Minute must be between 0 and 59.") }
    return errors
  }

  /// Encode this config as a UTF-8 JSON string for `--config-json`.
  public func encodedJSON() throws -> String {
    try encodeCompactJSON(self)
  }
}

/// Editable settings for `curation_export/config.json`.
public struct CurationExportConfig: Codable, Equatable, Sendable {
  public var outputDir: String
  public var keep: Int
  public var maxAgeDays: Int
  public var hour: Int
  public var minute: Int

  public init(
    outputDir: String = "",
    keep: Int = 30,
    maxAgeDays: Int = 7,
    hour: Int = 7,
    minute: Int = 0
  ) {
    self.outputDir = outputDir
    self.keep = keep
    self.maxAgeDays = maxAgeDays
    self.hour = hour
    self.minute = minute
  }

  private enum CodingKeys: String, CodingKey {
    case keep, hour, minute
    case outputDir = "output_dir"
    case maxAgeDays = "max_age_days"
  }

  /// Validate fields before saving, returning human-readable issues (empty when valid).
  public func validationErrors() -> [String] {
    var errors: [String] = []
    if !outputDir.hasPrefix("/") {
      errors.append("Output directory must be an absolute path.")
    } else if containsControlChar(outputDir) {
      errors.append("Output directory contains control characters.")
    }
    if keep < 0 { errors.append("Keep snapshots must be 0 or greater.") }
    if maxAgeDays < 1 { errors.append("Max age days must be 1 or greater.") }
    if !(0...23).contains(hour) { errors.append("Hour must be between 0 and 23.") }
    if !(0...59).contains(minute) { errors.append("Minute must be between 0 and 59.") }
    return errors
  }

  /// Encode this config as a UTF-8 JSON string for `--config-json`.
  public func encodedJSON() throws -> String {
    try encodeCompactJSON(self)
  }
}

/// Editable settings for `play_count_baseline/config.json`.
public struct PlayCountBaselineConfig: Codable, Equatable, Sendable {
  public var maxAgeDays: Int
  public var hour: Int
  public var minute: Int

  public init(
    maxAgeDays: Int = 7,
    hour: Int = 7,
    minute: Int = 15
  ) {
    self.maxAgeDays = maxAgeDays
    self.hour = hour
    self.minute = minute
  }

  private enum CodingKeys: String, CodingKey {
    case hour, minute
    case maxAgeDays = "max_age_days"
  }

  /// Validate fields before saving, returning human-readable issues (empty when valid).
  public func validationErrors() -> [String] {
    var errors: [String] = []
    if maxAgeDays < 1 { errors.append("Max age days must be 1 or greater.") }
    if !(0...23).contains(hour) { errors.append("Hour must be between 0 and 23.") }
    if !(0...59).contains(minute) { errors.append("Minute must be between 0 and 59.") }
    return errors
  }

  /// Encode this config as a UTF-8 JSON string for `--config-json`.
  public func encodedJSON() throws -> String {
    try encodeCompactJSON(self)
  }
}

/// Envelope returned by `menubar.py --mode config-set` (optional reapply metadata).
public struct ConfigSaveResponse: Decodable, Equatable, Sendable {
  public let saved: Bool
  public let agentUpdated: Bool?
  public let agentError: String?

  private enum CodingKeys: String, CodingKey {
    case saved
    case agentUpdated = "agent_updated"
    case agentError = "agent_error"
  }
}

/// Envelope returned by `menubar.py --mode config-get`.
public struct ConfigEnvelope<Value: Decodable & Equatable & Sendable>: Decodable, Equatable,
  Sendable
{
  public let target: String
  public let exists: Bool
  public let path: String
  public let config: Value
}

private func containsControlChar(_ value: String) -> Bool {
  value.unicodeScalars.contains { $0.value <= 0x1F || $0.value == 0x7F }
}

func encodeCompactJSON<T: Encodable>(_ value: T) throws -> String {
  let encoder = JSONEncoder()
  encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
  let data = try encoder.encode(value)
  // swiftlint:disable:next optional_data_string_conversion
  return String(decoding: data, as: UTF8.self)
}
