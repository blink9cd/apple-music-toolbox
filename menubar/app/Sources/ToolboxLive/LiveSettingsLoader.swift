// Live settings loading for Apple Music Toolbox: prefers local `settings.json` and falls
// back to bundled `homebrew-runtime.json` with symlink-following regular-file and directory
// probes.
//
// Excluded from coverage as a real-host Foundation/FileManager seam.
import Foundation
import MenubarKitCore
import ToolboxCore

extension AppState {
  private static func makeHomebrewLookup(home: URL) -> ToolboxSettings.HomebrewLookup {
    let probes = HomebrewProbes(
      isDirectory: { path in
        var isDir: ObjCBool = false
        return FileManager.default.fileExists(atPath: path, isDirectory: &isDir) && isDir.boolValue
      },
      fileExists: { path in
        var isDir: ObjCBool = false
        return FileManager.default.fileExists(atPath: path, isDirectory: &isDir) && !isDir.boolValue
      },
      isExecutable: { path in
        var isDir: ObjCBool = false
        return FileManager.default.fileExists(atPath: path, isDirectory: &isDir)
          && !isDir.boolValue
          && FileManager.default.isExecutableFile(atPath: path)
      }
    )
    return ToolboxSettings.HomebrewLookup(
      home: home.path,
      inheritedPath: ProcessInfo.processInfo.environment["PATH"],
      probes: probes
    )
  }

  /// Load local `settings.json` or fall back to bundled `homebrew-runtime.json`.
  static func loadLiveSettings(home: URL) -> Result<ToolboxSettings, SettingsProblem> {
    let settingsPath = home.appendingPathComponent(ToolboxSettings.settingsRelativePath).path
    let bundledURL = Bundle.main.url(
      forResource: HomebrewRuntimeSpec.resourceName, withExtension: nil)
    let loaded = ToolboxSettings.load(
      settingsExists: FileManager.default.fileExists(atPath: settingsPath),
      loadSettings: {
        ToolboxSettings.read(LocalFileReader.read(settingsPath, limit: ToolboxSettings.sizeLimit))
      },
      readBundledRuntime: {
        guard let bundledURL else { return .missing }
        return LocalFileReader.read(bundledURL.path, limit: HomebrewRuntimeSpec.maxBytes)
      },
      lookup: makeHomebrewLookup(home: home)
    )
    if case .success(let resolved) = loaded, let path = resolved.path {
      setenv("PATH", path, 1)
    }
    return loaded.map(\.settings)
  }

  /// Resolve a recovery runtime for `Repair settings.json` when `settings.json` failed to load.
  /// Call once at startup before background threads start because bundled resolution sets `PATH`.
  static func loadRepairFallbackSettings(home: URL) -> ToolboxSettings? {
    let bundledURL = Bundle.main.url(
      forResource: HomebrewRuntimeSpec.resourceName, withExtension: nil)
    let bundled = ToolboxSettings.load(
      settingsExists: false,
      loadSettings: { .failure(SettingsProblem(text: "unused")) },
      readBundledRuntime: {
        guard let bundledURL else { return .missing }
        return LocalFileReader.read(bundledURL.path, limit: HomebrewRuntimeSpec.maxBytes)
      },
      lookup: makeHomebrewLookup(home: home)
    )
    if case .success(let resolved) = bundled {
      if let path = resolved.path { setenv("PATH", path, 1) }
      return resolved.settings
    }
    return loadPartialSettingsForRepair(home: home)
  }

  /// Reuse validated `python` and `menubar.py` from a regular, readable `settings.json`
  /// when only other fields or the format number are invalid.
  private static func loadPartialSettingsForRepair(home: URL) -> ToolboxSettings? {
    let settingsPath = home.appendingPathComponent(ToolboxSettings.settingsRelativePath).path
    guard
      case .data(let data) = LocalFileReader.read(
        settingsPath, limit: ToolboxSettings.sizeLimit),
      let raw = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
      let python = raw["python"] as? String,
      let script = raw["menubar_script"] as? String,
      ToolboxSettings.isValidAbsolutePath(python),
      ToolboxSettings.isValidAbsolutePath(script),
      (script as NSString).lastPathComponent == "menubar.py"
    else { return nil }
    var pyIsDir: ObjCBool = false
    var scriptIsDir: ObjCBool = false
    let fileManager = FileManager.default
    guard fileManager.fileExists(atPath: python, isDirectory: &pyIsDir), !pyIsDir.boolValue,
      fileManager.isExecutableFile(atPath: python),
      fileManager.fileExists(atPath: script, isDirectory: &scriptIsDir), !scriptIsDir.boolValue
    else { return nil }
    let dataDir = home.appendingPathComponent(ToolboxSettings.defaultDataDirRelativePath).path
    return ToolboxSettings(
      format: ToolboxSettings.supportedFormat,
      python: python,
      menubarScript: script,
      stateFile: (dataDir as NSString).appendingPathComponent("state.json"),
      statusHTML: (dataDir as NSString).appendingPathComponent("status.html"),
      scrobblerLog: home.appendingPathComponent(ToolboxSettings.defaultScrobblerLogRelativePath)
        .path,
      watchPaths: [])
  }
}
