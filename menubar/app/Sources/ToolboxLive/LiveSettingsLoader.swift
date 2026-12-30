// Live settings loading for Apple Music Toolbox: prefers local `settings.json` and falls
// back to bundled `homebrew-runtime.json` with symlink-following regular-file and directory
// probes.
//
// Excluded from coverage as a real-host Foundation/FileManager seam.
import Darwin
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
  static func loadLiveSettings(home: URL) -> Result<ToolboxSettings.Loaded, SettingsProblem> {
    let settingsPath = home.appendingPathComponent(ToolboxSettings.settingsRelativePath).path
    let bundledURL = Bundle.main.url(
      forResource: HomebrewRuntimeSpec.resourceName, withExtension: nil)
    return ToolboxSettings.load(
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
  }

  /// Resolve a recovery runtime for `Repair settings.json` when `settings.json` failed to load.
  static func loadRepairFallbackSettings(home: URL) -> ToolboxSettings.Loaded? {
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
      return resolved
    }
    return loadPartialSettingsForRepair(home: home).map {
      ToolboxSettings.Loaded(settings: $0, path: nil)
    }
  }

  /// Check that `path` is a trusted regular file owned by the current user or root,
  /// not group- or world-writable, inside a safely owned non-world-writable parent directory.
  private static func isTrustedFile(_ path: String, requireExecutable: Bool) -> Bool {
    var statBuf = stat()
    guard stat(path, &statBuf) == 0, (statBuf.st_mode & S_IFMT) == S_IFREG else { return false }
    let uid = getuid()
    guard statBuf.st_uid == uid || statBuf.st_uid == 0 else { return false }
    guard (statBuf.st_mode & (S_IWGRP | S_IWOTH)) == 0 else { return false }
    if requireExecutable && access(path, X_OK) != 0 { return false }
    let parent = (path as NSString).deletingLastPathComponent
    var parentLstat = stat()
    var parentStat = stat()
    guard lstat(parent, &parentLstat) == 0, stat(parent, &parentStat) == 0 else { return false }
    guard parentLstat.st_uid == uid || parentLstat.st_uid == 0 else { return false }
    guard parentStat.st_uid == uid || parentStat.st_uid == 0 else { return false }
    if (parentLstat.st_mode & S_IFMT) != S_IFLNK && (parentLstat.st_mode & S_IWOTH) != 0 {
      return false
    }
    if (parentStat.st_mode & S_IWOTH) != 0 { return false }
    return true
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
      (script as NSString).lastPathComponent == "menubar.py",
      isTrustedFile(python, requireExecutable: true),
      isTrustedFile(script, requireExecutable: false)
    else { return nil }
    let dataDir = home.appendingPathComponent(ToolboxSettings.defaultDataDirRelativePath).path
    return ToolboxSettings(
      format: ToolboxSettings.supportedFormat,
      python: python,
      menubarScript: script,
      stateFile: (dataDir as NSString).appendingPathComponent("state.json"),
      statusHTML: (dataDir as NSString).appendingPathComponent("status.html"),
      watchPaths: [])
  }
}
