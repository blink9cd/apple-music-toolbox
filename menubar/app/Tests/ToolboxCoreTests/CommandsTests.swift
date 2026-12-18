import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

private let testSettings = ToolboxSettings(
  format: 1,
  python: "/usr/local/bin/python3",
  menubarScript: "/opt/toolbox/menubar/menubar.py",
  stateFile: "/var/tmp/amt/state.json",
  statusHTML: "/var/tmp/amt/status.html",
  scrobblerLog: "/var/tmp/amt/err.log",
  watchPaths: [])

@Test func refreshSwitchAndKickstartCommandsMatchCLIShape() {
  #expect(
    ToolboxCommands.refresh(testSettings)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: ["/opt/toolbox/menubar/menubar.py", "--mode", "refresh"],
        timeoutSeconds: 70))

  #expect(
    ToolboxCommands.switchAgent(testSettings, label: "local.listensmith.scrobbler", on: true)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "switch",
          "--agent", "local.listensmith.scrobbler", "--state", "on",
        ],
        timeoutSeconds: 30))

  #expect(
    ToolboxCommands.switchAgent(testSettings, label: "local.listensmith.scrobbler", on: false)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "switch",
          "--agent", "local.listensmith.scrobbler", "--state", "off",
        ],
        timeoutSeconds: 30))

  #expect(
    ToolboxCommands.kickstart(testSettings, label: "local.music-backup-check.daily")
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "kickstart",
          "--agent", "local.music-backup-check.daily",
        ],
        timeoutSeconds: 30))
}

@Test func loginToggleAndPrintDisabledCommandsMatchCLIShape() {
  #expect(
    ToolboxCommands.loginToggle(testSettings, on: true)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: ["/opt/toolbox/menubar/menubar.py", "--mode", "enable"],
        timeoutSeconds: 30))

  #expect(
    ToolboxCommands.loginToggle(testSettings, on: false)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: ["/opt/toolbox/menubar/menubar.py", "--mode", "disable"],
        timeoutSeconds: 30))

  #expect(
    ToolboxCommands.printDisabled(uid: 501)
      == Command(
        executable: "/bin/launchctl",
        arguments: ["print-disabled", "gui/501"],
        timeoutSeconds: 10))
}

@Test func failureExtractionCoversAllOutcomes() {
  let succeeded = CommandOutcome.exited(code: 0, output: Data("ok\n".utf8), errorTail: "")
  #expect(ToolboxCommands.commandFailure(for: succeeded) == nil)
  #expect(ToolboxCommands.switchFailure(for: succeeded) == nil)

  let both = CommandOutcome.exited(
    code: 1, output: Data("first line\nsecond\n".utf8), errorTail: "stderr line")
  #expect(ToolboxCommands.commandFailure(for: both) == "stderr line")
  #expect(ToolboxCommands.switchFailure(for: both) == "first line")

  let stdoutOnly = CommandOutcome.exited(code: 1, output: Data("out only".utf8), errorTail: "")
  #expect(ToolboxCommands.commandFailure(for: stdoutOnly) == "out only")

  let stderrOnly = CommandOutcome.exited(code: 2, output: Data(), errorTail: "err only")
  #expect(ToolboxCommands.switchFailure(for: stderrOnly) == "err only")

  let empty = CommandOutcome.exited(code: 3, output: Data(), errorTail: "")
  #expect(ToolboxCommands.commandFailure(for: empty) == "exit 3")
  #expect(ToolboxCommands.switchFailure(for: empty) == "exit 3")

  let invalidUTF8 = CommandOutcome.exited(code: 4, output: Data([0xFF, 0xFE]), errorTail: "")
  #expect(ToolboxCommands.commandFailure(for: invalidUTF8) == "exit 4")

  #expect(ToolboxCommands.commandFailure(for: .timedOut) == "timed out")
  #expect(
    ToolboxCommands.commandFailure(for: .couldNotStart("enoent")) == "could not start: enoent")
}
