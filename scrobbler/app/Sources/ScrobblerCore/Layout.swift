import Foundation

/// The scrobbler's names, version and home-relative paths.
///
/// Each constant restates one key of `layout.json`, the file the Python half reads at
/// runtime; `LayoutTests` fails when the two disagree, so the file stays the one source.
public enum Layout {
  /// The scrobbler's version, the `version` key.
  public static let version = "0.1.0"
  /// The `submission_client` every record names, the `submission_client` key.
  public static let submissionClient = "scrobbler"
  /// The app's bundle identifier and log subsystem, the `bundle_id` key.
  public static let bundleID = "local.listensmith.scrobbler"
  /// The launch agent's label, the `launchd_label` key.
  public static let launchdLabel = "local.listensmith.scrobbler"
  /// The name the app shows, the `display_name` key.
  public static let displayName = "Listensmith Scrobbler"
  /// The app bundle's folder name, the `app_name` key.
  public static let appName = "Listensmith Scrobbler.app"
  /// The executable's file name, the `executable` key.
  public static let executable = "scrobbler"
  /// The data folder, relative to the home folder, the `data_dir` key.
  public static let dataDir = "Library/Application Support/listensmith/scrobbler"
  /// The app folder, relative to the home folder, the `app_dir` key.
  public static let appDir = "Applications"
  /// The config file, relative to the home folder, the `config_file` key.
  public static let configFile = ".config/listensmith/scrobbler.json"
  /// The store's token file, relative to the home folder, the `token_file` key.
  public static let tokenFile = ".config/listensmith/token"
  /// The signing setting, relative to the home folder, the `signing_config` key.
  public static let signingConfig = ".config/swift_gate/signing.toml"
  /// The LaunchAgents folder, relative to the home folder, the `launch_agents_dir` key.
  public static let launchAgentsDir = "Library/LaunchAgents"
}

/// Every file and folder the scrobbler reads or writes, derived under one home folder.
///
/// The home is always given, never looked up here, so a test passes a folder of its own
/// and nothing reaches the real one.
public struct ScrobblerPaths: Equatable, Sendable {
  /// The data folder: the queue, the refused records, the state and the logs.
  public let dataDir: URL
  /// Records waiting to be sent.
  public let queueDir: URL
  /// Records the store refused.
  public let refusedDir: URL
  /// The status, open-play and lock files.
  public let stateDir: URL
  /// The heartbeat the Python status reads.
  public let statusFile: URL
  /// The play still being listened to.
  public let openPlayFile: URL
  /// The single-instance lock.
  public let lockFile: URL
  /// The launch agent's two log files.
  public let logsDir: URL
  /// The launch agent's standard output.
  public let outLog: URL
  /// The launch agent's standard error.
  public let errLog: URL
  /// The folder the installed app bundle lives in.
  public let appDir: URL
  /// The installed app bundle.
  public let appBundle: URL
  /// The scrobbler's config file.
  public let configFile: URL
  /// The store's token file.
  public let tokenFile: URL
  /// The signing setting, outside every checkout.
  public let signingConfig: URL
  /// The LaunchAgents folder.
  public let launchAgentsDir: URL
  /// The launch agent's property list.
  public let launchAgentPlist: URL

  /// Every path, each under `home`.
  public init(home: URL) {
    dataDir = home.appendingPathComponent(Layout.dataDir, isDirectory: true)
    queueDir = dataDir.appendingPathComponent("queue", isDirectory: true)
    refusedDir = dataDir.appendingPathComponent("refused", isDirectory: true)
    stateDir = dataDir.appendingPathComponent("state", isDirectory: true)
    statusFile = stateDir.appendingPathComponent("status.json")
    openPlayFile = stateDir.appendingPathComponent("open_play.json")
    lockFile = stateDir.appendingPathComponent("scrobbler.lock")
    logsDir = dataDir.appendingPathComponent("logs", isDirectory: true)
    outLog = logsDir.appendingPathComponent("out.log")
    errLog = logsDir.appendingPathComponent("err.log")
    appDir = home.appendingPathComponent(Layout.appDir, isDirectory: true)
    appBundle = appDir.appendingPathComponent(Layout.appName, isDirectory: true)
    configFile = home.appendingPathComponent(Layout.configFile)
    tokenFile = home.appendingPathComponent(Layout.tokenFile)
    signingConfig = home.appendingPathComponent(Layout.signingConfig)
    launchAgentsDir = home.appendingPathComponent(Layout.launchAgentsDir, isDirectory: true)
    launchAgentPlist = launchAgentsDir.appendingPathComponent("\(Layout.launchdLabel).plist")
  }

  /// Make the data folder and every folder the app writes in, each new one private to this
  /// user, leaving any that already exist and their contents in place.
  ///
  /// The data folder and each folder in it are opened without following a link, the
  /// folders in it inside the data folder's own descriptor, so a link at any of them is
  /// refused and nothing is made through one (`FileIO.openMadeFolder`).
  public func makeDataFolders() throws(FileIOError) {
    let data = try FileIO.openMadeFolder(dataDir, owning: dataDir)
    defer { close(data) }
    for folder in [queueDir, refusedDir, stateDir, logsDir] {
      close(try FileIO.openLevel(folder.lastPathComponent, in: data))
    }
  }
}
