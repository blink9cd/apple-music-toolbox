import Foundation

/// macOS System Settings Privacy & Security panes that resolve toolbox permission denials.
public enum SystemSettingsPane: String, Equatable, Sendable {
  /// Privacy & Security > Automation (Music.app control).
  case automation
  /// Privacy & Security > Full Disk Access (Time Machine `tmutil latestbackup`).
  case fullDiskAccess

  /// Deep-link URL opening this pane in macOS System Settings.
  public var url: URL {
    switch self {
    case .automation:
      // Constant macOS Privacy & Security deep-link URL always parses.
      URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation")!
    case .fullDiskAccess:
      // Constant macOS Privacy & Security deep-link URL always parses.
      URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles")!
    }
  }

  /// Short button label for opening this pane.
  public var buttonTitle: String {
    switch self {
    case .automation: "Open Automation Settings"
    case .fullDiskAccess: "Open Full Disk Access Settings"
    }
  }

  /// Return the pane suggested by a status or doctor line, if any.
  public static func recommended(for text: String) -> SystemSettingsPane? {
    let lower = text.lowercased()
    if lower.contains("full disk access") || lower.contains("tmutil latestbackup") {
      return .fullDiskAccess
    }
    if lower.contains("automation of music")
      || lower.contains("privacy & security, automation")
      || lower.contains("music has not answered")
    {
      return .automation
    }
    return nil
  }
}

/// Allowlisted toolbox components managed by `menubar.py --mode manage-component`.
public enum LifecycleTarget: String, CaseIterable, Identifiable, Sendable {
  case runner
  case scrobbler
  case curationExport = "curation_export"
  case backupCheck = "backup_check"
  case playCountBaseline = "play_count_baseline"
  case menubar

  public var id: String { rawValue }

  /// Human-readable component name.
  public var title: String {
    switch self {
    case .runner: "Runner"
    case .scrobbler: "Scrobbler"
    case .curationExport: "Curation Export"
    case .backupCheck: "Backup Check"
    case .playCountBaseline: "Play Count Baseline"
    case .menubar: "Toolbox Tray"
    }
  }
}

/// Allowlisted lifecycle operations for `menubar.py --mode manage-component`.
public enum LifecycleAction: String, CaseIterable, Sendable {
  case install
  case reinstall
  case uninstall
  case retireLegacy = "retire-legacy"

  /// Whether `text` reports an earlier app bundle copy that can be retired.
  public static func suggestsRetireLegacy(_ text: String) -> Bool {
    let lower = text.lowercased()
    return lower.contains("earlier copy") || lower.contains("retire legacy")
  }

  /// Whether any status line reports an earlier app bundle copy that can be retired.
  public static func suggestsRetireLegacy(_ lines: [String]) -> Bool {
    lines.contains { suggestsRetireLegacy($0) }
  }
}

/// Structured outcome returned by `menubar.py --mode manage-component`.
public struct LifecycleResult: Decodable, Equatable, Sendable {
  public let succeeded: Bool
  public let component: String
  public let action: String
  public let exitCode: Int
  public let summary: String
  public let stdout: String
  public let stderr: String

  private enum CodingKeys: String, CodingKey {
    case component, action, summary, stdout, stderr
    case succeeded = "ok"
    case exitCode = "exit_code"
  }
}

/// Structured outcome returned by `repair-settings` and `fix-token-permissions`.
public struct RepairActionResult: Decodable, Equatable, Sendable {
  public let succeeded: Bool
  public let summary: String
  public let path: String?
  public let mode: String?

  private enum CodingKeys: String, CodingKey {
    case summary, path, mode
    case succeeded = "ok"
  }
}

/// Editable loopback port settings for `~/.config/listensmith/scrobbler.json`.
public struct ScrobblerPortConfig: Codable, Equatable, Sendable {
  public static let defaultStorePort = 47831
  public static let defaultRelayPort = 47832
  public static let allowedPorts = 1024...65535

  public var storePort: Int
  public var relayPort: Int

  public init(storePort: Int = defaultStorePort, relayPort: Int = defaultRelayPort) {
    self.storePort = storePort
    self.relayPort = relayPort
  }

  private enum CodingKeys: String, CodingKey {
    case storePort = "store_port"
    case relayPort = "relay_port"
  }

  /// Validate port bounds and distinctness before saving.
  public func validationErrors() -> [String] {
    var errors: [String] = []
    if !Self.allowedPorts.contains(storePort) {
      errors.append("Store port must be between 1024 and 65535.")
    }
    if !Self.allowedPorts.contains(relayPort) {
      errors.append("Relay port must be between 1024 and 65535.")
    }
    if storePort == relayPort {
      errors.append("Store port and relay port must be different.")
    }
    return errors
  }

  /// Encode this config as compact UTF-8 JSON for `--config-json`.
  public func encodedJSON() throws -> String {
    try encodeCompactJSON(self)
  }
}
