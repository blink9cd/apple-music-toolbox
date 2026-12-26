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
        timeoutSeconds: 420))

  #expect(
    ToolboxCommands.switchAgent(testSettings, label: "local.listensmith.scrobbler", on: true)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "switch",
          "--agent", "local.listensmith.scrobbler", "--state", "on",
        ],
        timeoutSeconds: agentSwitchLimitSeconds))

  #expect(
    ToolboxCommands.switchAgent(testSettings, label: "local.listensmith.scrobbler", on: false)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "switch",
          "--agent", "local.listensmith.scrobbler", "--state", "off",
        ],
        timeoutSeconds: agentSwitchLimitSeconds))

  #expect(
    ToolboxCommands.kickstart(testSettings, label: "local.music-backup-check.daily")
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "kickstart",
          "--agent", "local.music-backup-check.daily",
        ],
        timeoutSeconds: 120))
}

@Test func loginToggleAndPrintDisabledCommandsMatchCLIShape() {
  #expect(
    ToolboxCommands.loginToggle(testSettings, on: true)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: ["/opt/toolbox/menubar/menubar.py", "--mode", "enable"],
        timeoutSeconds: agentSwitchLimitSeconds))

  #expect(
    ToolboxCommands.loginToggle(testSettings, on: false)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: ["/opt/toolbox/menubar/menubar.py", "--mode", "disable"],
        timeoutSeconds: agentSwitchLimitSeconds))

  #expect(
    ToolboxCommands.printDisabled(uid: 501)
      == Command(
        executable: "/bin/launchctl",
        arguments: ["print-disabled", "gui/501"],
        timeoutSeconds: 60))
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

@Test func onlyATimeoutOrARunningRefreshIsSlow() {
  let words = Data("timed out".utf8)
  #expect(ToolboxCommands.wasSlow(.timedOut))
  #expect(ToolboxCommands.wasSlow(.exited(code: 75, output: Data(), errorTail: "")))
  #expect(!ToolboxCommands.wasSlow(.exited(code: 1, output: words, errorTail: "timed out")))
  #expect(!ToolboxCommands.wasSlow(.exited(code: 0, output: words, errorTail: "")))
  #expect(!ToolboxCommands.wasSlow(.couldNotStart("timed out")))
}

@Test func theNotesHoldForARefreshThatNeverRan() {
  // Both also show when another refresh was running, which says nothing of this one's speed.
  for note in [ToolboxCommands.slowRefreshNote, ToolboxCommands.pageNotReadyNote] {
    #expect(!note.localizedCaseInsensitiveContains("slow"))
  }
}

@Test func refusedAndConfigCommandsMatchCLIShape() {
  #expect(
    ToolboxCommands.refusedList(testSettings)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: ["/opt/toolbox/menubar/menubar.py", "--mode", "refused-list"],
        timeoutSeconds: 120))

  #expect(
    ToolboxCommands.refusedRetry(testSettings, entry: "a.json")
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "refused-retry", "--entry=a.json",
        ],
        timeoutSeconds: 120))

  #expect(
    ToolboxCommands.refusedRetry(testSettings, entry: nil)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: ["/opt/toolbox/menubar/menubar.py", "--mode", "refused-retry", "--all"],
        timeoutSeconds: 120))

  #expect(
    ToolboxCommands.configGet(testSettings, target: .backupCheck)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "config-get", "--target", "backup_check",
        ],
        timeoutSeconds: 120))

  #expect(
    ToolboxCommands.configSet(testSettings, target: .curationExport, json: "{}")
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "config-set",
          "--target", "curation_export", "--config-json", "{}",
        ],
        timeoutSeconds: 120))
}

@Test func workflowAndDoctorCommandsMatchCLIShape() {
  #expect(
    ToolboxCommands.runWorkflow(testSettings, workflow: .phoneAudit, argsJSON: "{}")
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "run-workflow",
          "--workflow", "phone_audit", "--workflow-args", "{}",
        ],
        timeoutSeconds: 780))

  #expect(
    ToolboxCommands.doctor(testSettings)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: ["/opt/toolbox/menubar/menubar.py", "--mode", "doctor"],
        timeoutSeconds: 120))
}
