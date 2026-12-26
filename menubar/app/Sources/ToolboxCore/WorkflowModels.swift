import Foundation

/// Interactive workflow actions supported by `menubar.py --mode run-workflow`.
public enum WorkflowKind: String, CaseIterable, Identifiable, Sendable {
  case tagRefresh = "tag_refresh"
  case libraryAudit = "library_audit"
  case phoneAudit = "phone_audit"
  case playCountBaseline = "play_count_baseline"
  case backupCheck = "backup_check"
  case curationExport = "curation_export"
  case albumStats = "album_stats"

  public var id: String { rawValue }

  /// Human-readable workflow title.
  public var title: String {
    switch self {
    case .tagRefresh: "Tag Refresh"
    case .libraryAudit: "Library Audit"
    case .phoneAudit: "Phone Audit"
    case .playCountBaseline: "Play Count Baseline"
    case .backupCheck: "Backup Check"
    case .curationExport: "Curation Export"
    case .albumStats: "Album Stats"
    }
  }
}

/// Optional `listensmith store import` outcome attached to `play_count_baseline`.
public struct ImportResult: Decodable, Equatable, Sendable {
  public let succeeded: Bool
  public let exitCode: Int
  public let summary: String
  public let stdout: String
  public let stderr: String

  private enum CodingKeys: String, CodingKey {
    case summary, stdout, stderr
    case succeeded = "ok"
    case exitCode = "exit_code"
  }
}

/// Structured output returned by `menubar.py --mode run-workflow`.
public struct WorkflowResult: Decodable, Equatable, Sendable {
  public let workflow: String
  public let succeeded: Bool
  public let exportOk: Bool?
  public let exitCode: Int
  public let summary: String
  public let stdout: String
  public let stderr: String
  public let outputPath: String?
  public let importResult: ImportResult?

  /// Whether an audit or backup check completed with findings (`exit_code == 1`).
  public var hasFindings: Bool {
    (workflow == WorkflowKind.libraryAudit.rawValue
      || workflow == WorkflowKind.phoneAudit.rawValue
      || workflow == WorkflowKind.backupCheck.rawValue)
      && exitCode == 1
  }

  /// Whether `outputPath` holds a written report or export that can be opened in the UI.
  public var canOpenOutput: Bool {
    guard outputPath != nil else { return false }
    if succeeded || hasFindings || exportOk == true { return true }
    return workflow == WorkflowKind.playCountBaseline.rawValue && importResult != nil
  }

  private enum CodingKeys: String, CodingKey {
    case workflow, summary, stdout, stderr
    case succeeded = "ok"
    case exportOk = "export_ok"
    case exitCode = "exit_code"
    case outputPath = "output_path"
    case importResult = "import_result"
  }
}

private struct TagRefreshArgs: Encodable {
  let wholeLibrary: Bool
  let albums: [String]
  let tracks: [String]
  let tracksFrom: String?
  let batchSize: Int?
  let missingList: String?
  let remainingList: String?
  let dryRun: Bool

  private enum CodingKeys: String, CodingKey {
    case albums, tracks
    case wholeLibrary = "whole_library"
    case tracksFrom = "tracks_from"
    case batchSize = "batch_size"
    case missingList = "missing_list"
    case remainingList = "remaining_list"
    case dryRun = "dry_run"
  }
}

private struct LibraryAuditArgs: Encodable {
  let library: String
  let format: String
  let report: String?
  let decode: Bool
}

private struct PhoneAuditArgs: Encodable {
  let format: String
  let report: String?
  let udid: String?
}

private struct BaselineArgs: Encodable {
  let output: String
  let autoImport: Bool

  private enum CodingKeys: String, CodingKey {
    case output
    case autoImport = "auto_import"
  }
}

private struct BackupCheckArgs: Encodable {
  let useConfig: Bool
  let paths: [String]
  let maxBackupAgeDays: Int?
  let recordStatus: Bool
  let format: String

  private enum CodingKeys: String, CodingKey {
    case paths, format
    case useConfig = "use_config"
    case maxBackupAgeDays = "max_backup_age_days"
    case recordStatus = "record_status"
  }
}

private struct CurationExportArgs: Encodable {
  let useConfig: Bool
  let output: String?
  let outputDir: String?
  let keep: Int?
  let ifRunning: Bool

  private enum CodingKeys: String, CodingKey {
    case output, keep
    case useConfig = "use_config"
    case outputDir = "output_dir"
    case ifRunning = "if_running"
  }
}

private struct AlbumStatsArgs: Encodable {
  let artist: String
  let album: String
  let favoriteMinStars: Int?
  let timeout: Double?

  private enum CodingKeys: String, CodingKey {
    case artist, album, timeout
    case favoriteMinStars = "favorite_min_stars"
  }
}

/// Pure JSON builders for `--workflow-args`.
public enum WorkflowArgsBuilder {
  /// Default file extension for audit report outputs (`"text"` maps to `"txt"`).
  public static func auditFileExtension(for format: String) -> String {
    format == "text" ? "txt" : format
  }

  /// Encode `tag_refresh` workflow arguments as compact JSON.
  public static func tagRefresh(
    wholeLibrary: Bool,
    albums: [String],
    tracks: [String],
    tracksFrom: String,
    dryRun: Bool,
    batchSize: Int? = nil,
    missingList: String = "",
    remainingList: String = ""
  ) throws -> String {
    let payload = TagRefreshArgs(
      wholeLibrary: wholeLibrary,
      albums: albums,
      tracks: tracks,
      tracksFrom: tracksFrom.isEmpty ? nil : tracksFrom,
      batchSize: wholeLibrary ? batchSize : nil,
      missingList: !wholeLibrary && !missingList.isEmpty ? missingList : nil,
      remainingList: !wholeLibrary && !remainingList.isEmpty ? remainingList : nil,
      dryRun: dryRun)
    return try encodeCompactJSON(payload)
  }

  /// Encode `library_audit` workflow arguments as compact JSON.
  public static func libraryAudit(
    library: String, format: String, report: String, decode: Bool
  ) throws -> String {
    let payload = LibraryAuditArgs(
      library: library, format: format, report: report.isEmpty ? nil : report, decode: decode)
    return try encodeCompactJSON(payload)
  }

  /// Encode `phone_audit` workflow arguments as compact JSON.
  public static func phoneAudit(format: String, report: String, udid: String) throws -> String {
    let payload = PhoneAuditArgs(
      format: format,
      report: report.isEmpty ? nil : report,
      udid: udid.isEmpty ? nil : udid)
    return try encodeCompactJSON(payload)
  }

  /// Encode `play_count_baseline` workflow arguments as compact JSON.
  public static func playCountBaseline(output: String, autoImport: Bool) throws -> String {
    try encodeCompactJSON(BaselineArgs(output: output, autoImport: autoImport))
  }

  /// Encode ad-hoc `backup_check` workflow arguments as compact JSON.
  public static func backupCheck(
    useConfig: Bool,
    paths: [String],
    maxBackupAgeDays: Int?,
    recordStatus: Bool,
    format: String
  ) throws -> String {
    let payload = BackupCheckArgs(
      useConfig: useConfig,
      paths: useConfig ? [] : paths,
      maxBackupAgeDays: useConfig ? nil : maxBackupAgeDays,
      recordStatus: recordStatus,
      format: format)
    return try encodeCompactJSON(payload)
  }

  /// Encode ad-hoc `curation_export` workflow arguments as compact JSON.
  public static func curationExport(
    useConfig: Bool,
    output: String,
    outputDir: String,
    keep: Int?,
    ifRunning: Bool
  ) throws -> String {
    let payload = CurationExportArgs(
      useConfig: useConfig,
      output: !useConfig && !output.isEmpty ? output : nil,
      outputDir: !useConfig && !outputDir.isEmpty ? outputDir : nil,
      keep: !useConfig && !outputDir.isEmpty ? keep : nil,
      ifRunning: ifRunning)
    return try encodeCompactJSON(payload)
  }

  /// Encode `album_stats` workflow arguments as compact JSON.
  public static func albumStats(
    artist: String, album: String, favoriteMinStars: Int? = nil, timeout: Double? = nil
  ) throws -> String {
    try encodeCompactJSON(
      AlbumStatsArgs(
        artist: artist, album: album, favoriteMinStars: favoriteMinStars, timeout: timeout))
  }
}

/// Severity of one doctor preflight check.
public enum DoctorStatus: String, Decodable, Equatable, Sendable {
  case healthy = "ok"
  case warn
  case error
}

/// One preflight check entry returned by `menubar.py --mode doctor`.
public struct DoctorCheck: Decodable, Equatable, Identifiable, Sendable {
  public let id: String
  public let title: String
  public let status: DoctorStatus
  public let detail: String
  public let actionID: String?

  public init(
    id: String, title: String, status: DoctorStatus, detail: String, actionID: String? = nil
  ) {
    self.id = id
    self.title = title
    self.status = status
    self.detail = detail
    self.actionID = actionID
  }

  private enum CodingKeys: String, CodingKey {
    case id, title, status, detail
    case actionID = "action_id"
  }
}

/// Complete doctor report returned by `menubar.py --mode doctor`.
public struct DoctorReport: Decodable, Equatable, Sendable {
  public let healthy: Bool
  public let checks: [DoctorCheck]

  /// Whether preflight checks confirmed the `listensmith` CLI is available.
  public var hasListensmith: Bool {
    checks.first(where: { $0.id == "listensmith" })?.status == .healthy
  }

  private enum CodingKeys: String, CodingKey {
    case checks
    case healthy = "ok"
  }
}

/// Pure JSON decoders for every interactive backend response.
public enum ToolboxDecoders {
  public static func decodeRefusedList(_ data: Data) throws -> RefusedListResponse {
    try JSONDecoder().decode(RefusedListResponse.self, from: data)
  }

  public static func decodeRefusedRetry(_ data: Data) throws -> RefusedRetryResponse {
    try JSONDecoder().decode(RefusedRetryResponse.self, from: data)
  }

  public static func decodeBackupConfig(_ data: Data) throws -> ConfigEnvelope<BackupCheckConfig> {
    try JSONDecoder().decode(ConfigEnvelope<BackupCheckConfig>.self, from: data)
  }

  public static func decodeCurationConfig(
    _ data: Data
  ) throws -> ConfigEnvelope<CurationExportConfig> {
    try JSONDecoder().decode(ConfigEnvelope<CurationExportConfig>.self, from: data)
  }

  public static func decodeBaselineConfig(
    _ data: Data
  ) throws -> ConfigEnvelope<PlayCountBaselineConfig> {
    try JSONDecoder().decode(ConfigEnvelope<PlayCountBaselineConfig>.self, from: data)
  }

  public static func decodeScrobblerConfig(
    _ data: Data
  ) throws -> ConfigEnvelope<ScrobblerPortConfig> {
    try JSONDecoder().decode(ConfigEnvelope<ScrobblerPortConfig>.self, from: data)
  }

  public static func decodeConfigSave(_ data: Data) throws -> ConfigSaveResponse {
    try JSONDecoder().decode(ConfigSaveResponse.self, from: data)
  }

  public static func decodeWorkflowResult(_ data: Data) throws -> WorkflowResult {
    try JSONDecoder().decode(WorkflowResult.self, from: data)
  }

  public static func decodeDoctorReport(_ data: Data) throws -> DoctorReport {
    try JSONDecoder().decode(DoctorReport.self, from: data)
  }

  public static func decodeLifecycleResult(_ data: Data) throws -> LifecycleResult {
    try JSONDecoder().decode(LifecycleResult.self, from: data)
  }

  public static func decodeRepairResult(_ data: Data) throws -> RepairActionResult {
    try JSONDecoder().decode(RepairActionResult.self, from: data)
  }
}
