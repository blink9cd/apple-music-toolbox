import Foundation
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
