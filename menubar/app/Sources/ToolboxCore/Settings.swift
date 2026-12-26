import Foundation
import MenubarKitCore

/// How reading one small file ended. The live layer's reader produces it; the core turns it
/// into a value or a problem description.
public enum FileRead: Equatable, Sendable {
  /// The file's whole content.
  case data(Data)
  /// There is no file at the path.
  case missing
  /// The file is larger than the limit given.
  case tooLarge
  /// The file could not be read, for the reason given.
  case failed(String)
}

/// Why the settings file could not be used, as the line the menu shows.
public struct SettingsProblem: Error, Equatable, Sendable {
  /// The problem description.
  public let text: String

  /// Create a settings problem with `text`.
  public init(text: String) {
    self.text = text
  }
}

/// The installer's `settings.json`: interpreter, entry script, state/HTML/log paths, and
/// upstream watch paths.
public struct ToolboxSettings: Decodable, Equatable, Sendable {
  /// The largest settings file read, in bytes.
  public static let sizeLimit = 64 * 1024
  /// The one format this build reads.
  public static let supportedFormat = 1
  /// The app's display name shown in the menu title and accessibility labels.
  public static let displayName = "Apple Music Toolbox"
  /// The launchd label of the menu-bar app's own agent.
  public static let loginLabel = "local.apple-music-toolbox.menubar"
  /// The default launchd label of the scrobbler agent.
  public static let scrobblerLabel = "local.listensmith.scrobbler"
  /// The default launchd label of the daily curation export agent.
  public static let curationLabel = "local.music-curation-export.daily"
  /// The default launchd label of the daily backup check agent.
  public static let backupLabel = "local.music-backup-check.daily"
  /// The default launchd label of the daily play count baseline agent.
  public static let baselineLabel = "local.music-play-count-baseline.daily"
  /// The default settings path relative to the user's home directory.
  public static let settingsRelativePath =
    "Library/Application Support/apple_music_toolbox/menubar/settings.json"
  /// The default data directory relative to the user's home directory.
  public static let defaultDataDirRelativePath =
    "Library/Application Support/apple_music_toolbox/menubar"
  /// The default scrobbler error log path relative to the user's home directory.
  public static let defaultScrobblerLogRelativePath =
    "Library/Application Support/listensmith/scrobbler/logs/err.log"

  /// The format number.
  public let format: Int
  /// The Python interpreter that runs `menubar.py`.
  public let python: String
  /// The installed `menubar.py` entry script.
  public let menubarScript: String
  /// The path to `state.json`.
  public let stateFile: String
  /// The path to `status.html`.
  public let statusHTML: String
  /// The path to the scrobbler error log.
  public let scrobblerLog: String
  /// Upstream state/config files watched for changes.
  public let watchPaths: [String]

  /// Construct settings from explicit fields.
  public init(
    format: Int,
    python: String,
    menubarScript: String,
    stateFile: String,
    statusHTML: String,
    scrobblerLog: String,
    watchPaths: [String]
  ) {
    self.format = format
    self.python = python
    self.menubarScript = menubarScript
    self.stateFile = stateFile
    self.statusHTML = statusHTML
    self.scrobblerLog = scrobblerLog
    self.watchPaths = watchPaths
  }

  private enum CodingKeys: String, CodingKey {
    case format, python
    case menubarScript = "menubar_script"
    case stateFile = "state_file"
    case statusHTML = "status_html"
    case scrobblerLog = "scrobbler_log"
    case watchPaths = "watch_paths"
  }

  /// Decode `read` into validated `ToolboxSettings`, or return a `SettingsProblem`.
  public static func read(_ read: FileRead) -> Result<ToolboxSettings, SettingsProblem> {
    switch read {
    case .missing:
      .failure(SettingsProblem(text: "settings file missing"))
    case .tooLarge:
      .failure(SettingsProblem(text: "settings file too large"))
    case .failed(let reason):
      .failure(SettingsProblem(text: "settings unreadable: \(reason)"))
    case .data(let data):
      decode(data)
    }
  }

  /// Decode and validate `data`, refusing malformed, invalid, or unsupported format versions.
  private static func decode(_ data: Data) -> Result<ToolboxSettings, SettingsProblem> {
    guard let settings = try? JSONDecoder().decode(ToolboxSettings.self, from: data) else {
      return .failure(SettingsProblem(text: "settings file malformed"))
    }
    guard settings.format == supportedFormat else {
      return .failure(
        SettingsProblem(text: "settings file format \(settings.format) is not supported"))
    }
    guard isValid(settings) else {
      return .failure(SettingsProblem(text: "settings file malformed"))
    }
    return .success(settings)
  }

  /// Whether `value` contains any ASCII control character (`0x00...0x1F` or `0x7F`).
  private static func hasControlChar(_ value: String) -> Bool {
    value.unicodeScalars.contains { $0.value <= 0x1F || $0.value == 0x7F }
  }

  /// Whether `path` is a non-empty absolute path free of ASCII control characters.
  public static func isValidAbsolutePath(_ path: String) -> Bool {
    path.hasPrefix("/") && !hasControlChar(path)
  }

  /// Whether every path in `settings` is safe to pass to child commands or watchers.
  private static func isValid(_ settings: ToolboxSettings) -> Bool {
    let requiredPaths = [
      settings.python, settings.menubarScript, settings.stateFile,
      settings.statusHTML, settings.scrobblerLog,
    ]
    return requiredPaths.allSatisfy(isValidAbsolutePath)
      && settings.watchPaths.allSatisfy(isValidAbsolutePath)
  }

  /// Resolved settings plus an optional synthesized Homebrew `PATH`.
  public struct Loaded: Equatable, Sendable {
    /// The resolved tray settings.
    public let settings: ToolboxSettings
    /// Synthesized child `PATH` when loaded from bundled Homebrew metadata, else `nil`.
    public let path: String?

    /// Construct a loaded settings result.
    public init(settings: ToolboxSettings, path: String?) {
      self.settings = settings
      self.path = path
    }
  }

  /// Injectable filesystem and environment lookup used when resolving Homebrew metadata.
  public struct HomebrewLookup: Sendable {
    /// The user's home directory path.
    public let home: String
    /// Homebrew roots searched in order.
    public let roots: [String]
    /// Inherited `PATH` environment value, if any.
    public let inheritedPath: String?
    /// Injectable directory, regular-file, and executable probes.
    public let probes: HomebrewProbes

    /// Construct a lookup configuration.
    public init(
      home: String,
      roots: [String] = HomebrewRuntime.defaultRoots,
      inheritedPath: String? = nil,
      probes: HomebrewProbes
    ) {
      self.home = home
      self.roots = roots
      self.inheritedPath = inheritedPath
      self.probes = probes
    }
  }

  /// Build `ToolboxSettings` from a resolved portable Homebrew runtime and user `home`.
  public static func fromHomebrewRuntime(
    _ runtime: ResolvedHomebrewRuntime,
    home: String
  ) -> ToolboxSettings {
    let dataDir = (home as NSString).appendingPathComponent(defaultDataDirRelativePath)
    let stateFile = (dataDir as NSString).appendingPathComponent("state.json")
    let statusHTML = (dataDir as NSString).appendingPathComponent("status.html")
    let scrobblerLog = (home as NSString).appendingPathComponent(defaultScrobblerLogRelativePath)
    return ToolboxSettings(
      format: supportedFormat,
      python: runtime.python,
      menubarScript: runtime.script,
      stateFile: stateFile,
      statusHTML: statusHTML,
      scrobblerLog: scrobblerLog,
      watchPaths: []
    )
  }

  /// Load local `settings.json` when present; otherwise fall back to bundled
  /// `homebrew-runtime.json` and resolve the backing Homebrew formula at runtime.
  public static func load(
    settingsExists: Bool,
    loadSettings: () -> Result<ToolboxSettings, SettingsProblem>,
    readBundledRuntime: () -> FileRead,
    lookup: HomebrewLookup
  ) -> Result<Loaded, SettingsProblem> {
    HomebrewRuntime.loadWithFallback(
      settingsExists: settingsExists,
      loadSettings: { loadSettings().map { Loaded(settings: $0, path: nil) } },
      loadBundledRuntime: {
        switch readBundledRuntime() {
        case .missing:
          return .failure(SettingsProblem(text: "settings file missing"))
        case .tooLarge:
          return .failure(SettingsProblem(text: "bundled homebrew runtime too large"))
        case .failed(let reason):
          return .failure(SettingsProblem(text: "bundled homebrew runtime unreadable: \(reason)"))
        case .data(let data):
          switch HomebrewRuntimeSpec.decode(data) {
          case .failure(let error):
            return .failure(SettingsProblem(text: error.description))
          case .success(let runtimeConfig):
            switch HomebrewRuntime.resolve(
              runtimeConfig,
              roots: lookup.roots,
              inheritedPath: lookup.inheritedPath,
              probes: lookup.probes
            ) {
            case .failure(let error):
              return .failure(SettingsProblem(text: error.description))
            case .success(let resolved):
              let settings = fromHomebrewRuntime(resolved, home: lookup.home)
              return .success(Loaded(settings: settings, path: resolved.path))
            }
          }
        }
      }
    )
  }
}
