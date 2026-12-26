import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

private func validSettingsJSON(
  format: Int = 1,
  python: String = "/usr/local/bin/python3",
  menubarScript: String = "/opt/toolbox/menubar/menubar.py",
  stateFile: String = "/var/tmp/amt/state.json",
  statusHTML: String = "/var/tmp/amt/status.html",
  scrobblerLog: String = "/var/tmp/amt/err.log",
  watchPaths: [String] = ["/var/tmp/amt/scrobbler.json", "/var/tmp/amt/backup.json"]
) -> Data {
  let payload: [String: Any] = [
    "format": format,
    "python": python,
    "menubar_script": menubarScript,
    "state_file": stateFile,
    "status_html": statusHTML,
    "scrobbler_log": scrobblerLog,
    "watch_paths": watchPaths,
  ]
  guard let data = try? JSONSerialization.data(withJSONObject: payload) else {
    fatalError("invalid fixture")
  }
  return data
}

@Test func validSettingsDecodeAllFields() {
  let result = ToolboxSettings.read(.data(validSettingsJSON()))
  #expect(
    result
      == .success(
        ToolboxSettings(
          format: 1,
          python: "/usr/local/bin/python3",
          menubarScript: "/opt/toolbox/menubar/menubar.py",
          stateFile: "/var/tmp/amt/state.json",
          statusHTML: "/var/tmp/amt/status.html",
          scrobblerLog: "/var/tmp/amt/err.log",
          watchPaths: ["/var/tmp/amt/scrobbler.json", "/var/tmp/amt/backup.json"])))
}

@Test func fileReadErrorsMapToProblems() {
  #expect(
    ToolboxSettings.read(.missing) == .failure(SettingsProblem(text: "settings file missing")))
  #expect(
    ToolboxSettings.read(.tooLarge) == .failure(SettingsProblem(text: "settings file too large")))
  #expect(
    ToolboxSettings.read(.failed("denied"))
      == .failure(SettingsProblem(text: "settings unreadable: denied")))
}

@Test func malformedOrUnsupportedFormatIsRejected() {
  #expect(
    ToolboxSettings.read(.data(Data("not json".utf8)))
      == .failure(SettingsProblem(text: "settings file malformed")))
  #expect(
    ToolboxSettings.read(.data(validSettingsJSON(format: 2)))
      == .failure(SettingsProblem(text: "settings file format 2 is not supported")))
}

@Test func relativeEmptyOrControlCharacterPathsAreRejected() {
  #expect(
    ToolboxSettings.read(.data(validSettingsJSON(python: "python3")))
      == .failure(SettingsProblem(text: "settings file malformed")))
  #expect(
    ToolboxSettings.read(.data(validSettingsJSON(menubarScript: "")))
      == .failure(SettingsProblem(text: "settings file malformed")))
  #expect(
    ToolboxSettings.read(.data(validSettingsJSON(stateFile: "/tmp/bad\npath")))
      == .failure(SettingsProblem(text: "settings file malformed")))
  #expect(
    ToolboxSettings.read(.data(validSettingsJSON(statusHTML: "/tmp/bad\u{7F}path")))
      == .failure(SettingsProblem(text: "settings file malformed")))
  #expect(
    ToolboxSettings.read(.data(validSettingsJSON(watchPaths: ["relative/path.json"])))
      == .failure(SettingsProblem(text: "settings file malformed")))
}

private func emptyLookup() -> ToolboxSettings.HomebrewLookup {
  ToolboxSettings.HomebrewLookup(
    home: "/var/tmp/example",
    probes: HomebrewProbes(
      isDirectory: { _ in false },
      fileExists: { _ in false },
      isExecutable: { _ in false }
    )
  )
}

@Test func loadPrefersSettingsJsonOverBundledHomebrewRuntime() throws {
  var bundledRead = false
  let loaded = try ToolboxSettings.load(
    settingsExists: true,
    loadSettings: { ToolboxSettings.read(.data(validSettingsJSON())) },
    readBundledRuntime: {
      bundledRead = true
      return .missing
    },
    lookup: emptyLookup()
  ).get()
  #expect(!bundledRead)
  #expect(loaded.settings.python == "/usr/local/bin/python3")
  #expect(loaded.path == nil)
}

@Test func loadFallsBackToBundledHomebrewRuntimeWhenSettingsMissing() throws {
  let bundled = """
    {
      "formula": "apple-music-toolbox",
      "python_rel": "libexec/venv/bin/python",
      "script_rel": "libexec/menubar/menubar.py"
    }
    """
  let prefix = "/opt/homebrew/opt/apple-music-toolbox"
  let dirs: Set<String> = [prefix]
  let files: Set<String> = ["\(prefix)/libexec/menubar/menubar.py"]
  let execs: Set<String> = ["\(prefix)/libexec/venv/bin/python"]
  let lookup = ToolboxSettings.HomebrewLookup(
    home: "/var/tmp/example",
    inheritedPath: "/usr/bin:/bin",
    probes: HomebrewProbes(
      isDirectory: { dirs.contains($0) },
      fileExists: { files.contains($0) },
      isExecutable: { execs.contains($0) }
    )
  )

  let loaded = try ToolboxSettings.load(
    settingsExists: false,
    loadSettings: { .failure(SettingsProblem(text: "unused")) },
    readBundledRuntime: { .data(Data(bundled.utf8)) },
    lookup: lookup
  ).get()

  #expect(loaded.settings.python == "\(prefix)/libexec/venv/bin/python")
  #expect(loaded.settings.menubarScript == "\(prefix)/libexec/menubar/menubar.py")
  #expect(
    loaded.settings.stateFile
      == "/var/tmp/example/Library/Application Support/apple_music_toolbox/menubar/state.json")
  #expect(loaded.path == "\(prefix)/bin:/opt/homebrew/bin:/usr/bin:/bin")
}

@Test func loadReportsBundledRuntimeFileReadProblems() {
  let missing = ToolboxSettings.load(
    settingsExists: false,
    loadSettings: { .failure(SettingsProblem(text: "unused")) },
    readBundledRuntime: { .missing },
    lookup: emptyLookup()
  )
  #expect(missing == .failure(SettingsProblem(text: "settings file missing")))

  let tooLarge = ToolboxSettings.load(
    settingsExists: false,
    loadSettings: { .failure(SettingsProblem(text: "unused")) },
    readBundledRuntime: { .tooLarge },
    lookup: emptyLookup()
  )
  #expect(tooLarge == .failure(SettingsProblem(text: "bundled homebrew runtime too large")))

  let unreadable = ToolboxSettings.load(
    settingsExists: false,
    loadSettings: { .failure(SettingsProblem(text: "unused")) },
    readBundledRuntime: { .failed("denied") },
    lookup: emptyLookup()
  )
  #expect(
    unreadable == .failure(SettingsProblem(text: "bundled homebrew runtime unreadable: denied")))
}

@Test func loadReportsBundledRuntimeDecodeAndResolutionProblems() {
  let malformed = ToolboxSettings.load(
    settingsExists: false,
    loadSettings: { .failure(SettingsProblem(text: "unused")) },
    readBundledRuntime: { .data(Data("{".utf8)) },
    lookup: emptyLookup()
  )
  #expect(malformed == .failure(SettingsProblem(text: HomebrewRuntimeError.malformed.description)))

  let missingFormulaJSON = """
    {
      "formula": "apple-music-toolbox",
      "python_rel": "libexec/venv/bin/python",
      "script_rel": "libexec/menubar/menubar.py"
    }
    """
  let missingFormula = ToolboxSettings.load(
    settingsExists: false,
    loadSettings: { .failure(SettingsProblem(text: "unused")) },
    readBundledRuntime: { .data(Data(missingFormulaJSON.utf8)) },
    lookup: emptyLookup()
  )
  if case .failure(let problem) = missingFormula {
    #expect(problem.text.contains("brew install apple-music-toolbox"))
  } else {
    Issue.record("expected missing formula failure")
  }
}
