import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

@testable import ToolboxLive

private let healthyStateJSON = """
  {
    "format": 1,
    "generated_at": "2026-12-13T15:59:30Z",
    "runner": {
      "installed": true,
      "healthy": true,
      "summary": "Runner signed and ready",
      "app_path": "/Applications/Apple Music Toolbox Runner.app"
    },
    "jobs": [
      {
        "id": "scrobbler",
        "title": "Scrobbler",
        "label": "local.listensmith.scrobbler",
        "kind": "daemon",
        "installed": true,
        "verdict": "healthy",
        "summary": "Healthy",
        "reasons": [],
        "last_activity_at": "2026-12-13T15:59:00Z",
        "schedule": null,
        "log_path": "/var/tmp/err.log"
      },
      {
        "id": "curation",
        "title": "Curation Export",
        "label": "local.music-curation-export.daily",
        "kind": "scheduled",
        "installed": true,
        "verdict": "healthy",
        "summary": "Healthy",
        "reasons": [],
        "last_activity_at": "2026-12-13T08:00:00Z",
        "schedule": "08:00",
        "log_path": null
      }
    ]
  }
  """

@MainActor
@Test func openStatusWindowRefreshesWhenHTMLMissingThenOpens() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  harness.state.openStatusWindow()
  #expect(harness.runner.commands.count == 1)
  #expect(harness.runner.commands[0] == ToolboxCommands.refresh(scratch.settings()))

  harness.runner.answer(ScriptedRunner.success())
  #expect(harness.recorder.openedPaths == [scratch.statusHTMLPath])

  // Once HTML exists on disk, opening does not re-run refresh.
  try scratch.write("<html></html>", to: scratch.statusHTMLPath)
  harness.state.openStatusWindow()
  #expect(harness.runner.commands.count == 1)
  #expect(harness.recorder.openedPaths == [scratch.statusHTMLPath, scratch.statusHTMLPath])
}

@MainActor
@Test func menuOpenedRefreshesStateAndLaunchdOverrides() throws {
  let scratch = try Scratch()
  try scratch.write(healthyStateJSON, to: scratch.stateFilePath)
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  harness.state.start()
  // start() triggers print-disabled and an initial refresh.
  #expect(harness.runner.commands.count == 2)
  #expect(harness.state.refreshing)
  harness.runner.answer(ScriptedRunner.success("\"local.listensmith.scrobbler\" => disabled\n"))
  harness.runner.answer(ScriptedRunner.success())
  #expect(!harness.state.refreshing)
  #expect(!harness.state.isAgentOn("local.listensmith.scrobbler"))

  harness.state.menuOpened()
  // menuOpened triggers print-disabled + refresh.
  #expect(harness.runner.commands.count == 4)
  #expect(harness.state.refreshing)
  harness.runner.answer(ScriptedRunner.success(""))
  harness.runner.answer(ScriptedRunner.success())
  #expect(!harness.state.refreshing)
  #expect(harness.state.isAgentOn("local.listensmith.scrobbler"))
  harness.state.stop()
}

@MainActor
@Test func kickstartSwitchAgentAndLoginToggleWorkWithGuards() throws {
  let scratch = try Scratch()
  try scratch.write(healthyStateJSON, to: scratch.stateFilePath)
  let harness = makeState(scratch, settings: .success(scratch.settings()))

  // Kickstart sets pending and ignores duplicate taps while in flight.
  harness.state.kickstart(label: ToolboxSettings.curationLabel)
  harness.state.kickstart(label: ToolboxSettings.curationLabel)
  #expect(harness.runner.commands.count == 1)
  #expect(harness.state.pending.contains(AppState.kickstartKey(ToolboxSettings.curationLabel)))
  #expect(!harness.state.pending.contains(AppState.switchKey(ToolboxSettings.curationLabel)))
  harness.runner.answer(.exited(code: 2, output: Data(), errorTail: "ERROR: no plist"))
  #expect(!harness.state.pending.contains(AppState.kickstartKey(ToolboxSettings.curationLabel)))

  // Switch agent runs switch command then refreshes launchd overrides.
  harness.state.setAgent(label: ToolboxSettings.scrobblerLabel, on: false)
  #expect(harness.runner.commands.count == 2)
  #expect(harness.state.pending.contains(AppState.switchKey(ToolboxSettings.scrobblerLabel)))
  harness.runner.answer(ScriptedRunner.success())
  #expect(harness.runner.commands.count == 3)
  harness.runner.answer(
    ScriptedRunner.success("\"local.listensmith.scrobbler\" => disabled\n"))
  #expect(!harness.state.pending.contains(AppState.switchKey(ToolboxSettings.scrobblerLabel)))
  #expect(!harness.state.isAgentOn(ToolboxSettings.scrobblerLabel))

  // Switching Start at login off quits after the command succeeds.
  harness.state.setLogin(on: false)
  #expect(harness.runner.commands.count == 4)
  harness.runner.answer(ScriptedRunner.success())
  #expect(harness.recorder.quitCount == 1)
  harness.runner.answer(ScriptedRunner.success())

  // Open scrobbler log routes through openPath.
  harness.state.openScrobblerLog()
  #expect(harness.recorder.openedPaths == [scratch.scrobblerLogPath])
}

@MainActor
@Test func openStatusWindowReportsErrorWithoutSettingsAndCoalescesRefresh() throws {
  let scratch = try Scratch()
  let broken = makeState(scratch, settings: ToolboxSettings.read(.missing))
  broken.state.openStatusWindow()
  #expect(broken.recorder.openedPaths.isEmpty)
  #expect(broken.state.openStatusFailure != nil)

  let harness = makeState(scratch, settings: .success(scratch.settings()))
  harness.state.refreshNow()
  harness.state.openStatusWindow()
  // Only one refresh command runs; openStatusWindow coalesces onto it.
  #expect(harness.runner.commands.count == 1)
  harness.runner.answer(ScriptedRunner.success())
  #expect(harness.recorder.openedPaths == [scratch.statusHTMLPath])
}

@MainActor
@Test func refusedListAndRetryActionsUpdateState() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))

  harness.state.loadRefused()
  #expect(harness.runner.commands.last == ToolboxCommands.refusedList(scratch.settings()))
  let listJSON = """
    {
      "refused_dir": "/var/tmp/refused",
      "entries": [{
        "filename": "a.json", "size_bytes": 12, "listened_at": 1,
        "artist_name": "A", "track_name": "T", "release_name": "", "findings": ["bad"]
      }]
    }
    """
  harness.runner.answer(ScriptedRunner.success(listJSON))
  #expect(harness.state.panel.refusedEntries.count == 1)

  harness.state.retryRefused(entry: "a.json")
  let expectedRetry = ToolboxCommands.refusedRetry(scratch.settings(), entry: "a.json")
  #expect(harness.runner.commands.last == expectedRetry)
  harness.runner.answer(ScriptedRunner.success("{\"retried\":[\"a.json\"],\"failed\":[]}"))
  harness.runner.answer(
    ScriptedRunner.success("{\"refused_dir\":\"/var/tmp/refused\",\"entries\":[]}"))
  harness.runner.answer(ScriptedRunner.success())
  #expect(harness.state.panel.refusedEntries.isEmpty)
  #expect(harness.state.panel.refusedMessage != nil)
}

@MainActor
@Test func configWorkflowAndDoctorActionsUpdateState() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))

  harness.state.loadConfigs()
  let backupJSON = """
    {
      "target": "backup_check", "exists": true, "path": "/tmp/b.json",
      "config": {
        "paths": ["/Music"], "max_backup_age_days": 7,
        "max_status_age_days": 2, "hour": 7, "minute": 30
      }
    }
    """
  let curationJSON = """
    {
      "target": "curation_export", "exists": true, "path": "/tmp/c.json",
      "config": {"output_dir": "/Backups", "keep": 30, "max_age_days": 7, "hour": 7, "minute": 0}
    }
    """
  let baselineJSON = """
    {
      "target": "play_count_baseline", "exists": true, "path": "/tmp/p.json",
      "config": {"max_age_days": 7, "hour": 7, "minute": 15}
    }
    """
  let scrobblerJSON = """
    {
      "target": "scrobbler", "exists": true, "path": "/tmp/scrobbler.json",
      "config": {"store_port": 48001, "relay_port": 48002}
    }
    """
  harness.runner.answer(ScriptedRunner.success(backupJSON))
  harness.runner.answer(ScriptedRunner.success(curationJSON))
  harness.runner.answer(ScriptedRunner.success(baselineJSON))
  harness.runner.answer(ScriptedRunner.success(scrobblerJSON))
  #expect(harness.state.panel.backupConfig.paths == ["/Music"])
  #expect(harness.state.panel.curationConfig.outputDir == "/Backups")
  #expect(harness.state.panel.baselineConfig.minute == 15)
  #expect(harness.state.panel.scrobblerConfig.storePort == 48001)

  harness.state.saveBackupConfig(harness.state.panel.backupConfig)
  harness.runner.answer(ScriptedRunner.success("{\"saved\":true}"))
  harness.runner.answer(ScriptedRunner.success())
  #expect(harness.state.panel.configMessage != nil)
}

@MainActor
@Test func workflowAndDoctorActionsUpdateState() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))

  harness.state.runWorkflow(.phoneAudit, argsJSON: "{\"format\":\"text\"}")
  let wfJSON = """
    {
      "workflow": "phone_audit", "ok": true, "exit_code": 0, "summary": "All clean",
      "stdout": "ok", "stderr": "", "output_path": null, "import_result": null
    }
    """
  harness.runner.answer(ScriptedRunner.success(wfJSON))
  #expect(harness.state.panel.workflowResults[.phoneAudit]?.succeeded == true)

  harness.state.loadDoctor()
  let docJSON = """
    {"ok": true, "checks": [{"id": "python", "title": "Python", "status": "ok", "detail": "3.14"}]}
    """
  harness.runner.answer(ScriptedRunner.success(docJSON))
  #expect(harness.state.panel.doctorReport?.healthy == true)
  #expect(harness.state.panel.doctorReport?.checks.count == 1)
}

@MainActor
@Test func rerunWorkflowClearsStaleResultBeforeShowingNonJSONFailure() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))

  harness.state.runWorkflow(.phoneAudit, argsJSON: "{\"format\":\"text\"}")
  let okJSON = """
    {
      "workflow": "phone_audit", "ok": true, "exit_code": 0, "summary": "All clean",
      "stdout": "ok", "stderr": "", "output_path": null, "import_result": null
    }
    """
  harness.runner.answer(ScriptedRunner.success(okJSON))
  #expect(harness.state.panel.workflowResults[.phoneAudit]?.succeeded == true)

  harness.state.runWorkflow(.phoneAudit, argsJSON: "{\"format\":\"text\"}")
  #expect(harness.state.panel.workflowResults[.phoneAudit] == nil)
  harness.runner.answer(.exited(code: 2, output: Data(), errorTail: "ERROR: failed"))
  #expect(harness.state.panel.workflowResults[.phoneAudit] == nil)
  #expect(harness.state.panel.workflowErrors[.phoneAudit] == "ERROR: failed")
}

@MainActor
@Test func aSlowRefreshIsNoFailureAndAFailureOutlastsIt() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  let state = harness.state
  #expect(state.bar == BarState(count: nil, dot: nil))
  for slow in [CommandOutcome.timedOut, .exited(code: 75, output: Data(), errorTail: "busy")] {
    state.refreshNow()
    harness.runner.answer(slow)
    #expect(state.refreshWasSlow)
    #expect(state.refreshFailure == nil)
    #expect(state.bar == BarState(count: nil, dot: nil))
  }
  state.refreshNow()
  harness.runner.answer(.exited(code: 1, output: Data(), errorTail: "ERROR: disk full"))
  #expect(state.refreshFailure == "ERROR: disk full")
  #expect(!state.refreshWasSlow)
  #expect(state.bar == BarState(count: nil, dot: .attention))
  state.refreshNow()
  harness.runner.answer(.timedOut)
  #expect(state.refreshFailure == "ERROR: disk full")
  #expect(state.bar == BarState(count: nil, dot: .attention))
  state.refreshNow()
  harness.runner.answer(ScriptedRunner.success())
  #expect(state.refreshFailure == nil)
  #expect(!state.refreshWasSlow)
}

@MainActor
@Test func aSlowRefreshLeavesAMissingStatusPageUnopened() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  harness.state.openStatusWindow()
  harness.runner.answer(.timedOut)
  #expect(harness.recorder.openedPaths.isEmpty)
  #expect(harness.state.openStatusFailure == ToolboxCommands.pageNotReadyNote)
}

@MainActor
@Test func theTickCollectsEveryFiveMinutesAndNeverTwiceAtOnce() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  let refresh = ToolboxCommands.refresh(scratch.settings())
  func refreshes() -> Int { harness.runner.commands.filter { $0 == refresh }.count }
  harness.state.start()
  defer { harness.state.stop() }
  #expect(refreshes() == 1)
  // No state file yet, but one refresh is already running.
  harness.clock.fireRepeating()
  #expect(refreshes() == 1)
  harness.runner.answer(ScriptedRunner.success())
  harness.runner.answer(ScriptedRunner.success())

  // Generated 30 s before the harness's fixed time: nothing is due.
  try scratch.write(healthyStateJSON, to: scratch.stateFilePath)
  harness.clock.fireRepeating()
  #expect(refreshes() == 1)

  // Six minutes old is due, long before it is stale.
  let older = healthyStateJSON.replacingOccurrences(of: "T15:59:30Z", with: "T15:54:00Z")
  try scratch.write(older, to: scratch.stateFilePath)
  harness.clock.fireRepeating()
  #expect(refreshes() == 2)
  #expect(!harness.state.menu.isStale)
}

@MainActor
@Test func anHourAwakeWithoutAnyAnswerTurnsTheBarOrange() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  harness.clock.now = 3599
  harness.state.reload()
  #expect(harness.state.bar == BarState(count: nil, dot: nil))
  harness.clock.now = 3600
  harness.state.reload()
  #expect(harness.state.bar == BarState(count: nil, dot: .attention))
}

@MainActor
@Test func saveConfigDoesNotSetSuccessBannerWhenAgentUpdateFails() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  let cfg = BackupCheckConfig(
    paths: ["/Music"], maxBackupAgeDays: 7, maxStatusAgeDays: 2, hour: 7, minute: 30)
  harness.state.saveBackupConfig(cfg)
  harness.runner.answer(
    ScriptedRunner.success(
      #"{"saved":true,"agent_updated":false,"agent_error":"launchctl failed"}"#))
  harness.runner.answer(ScriptedRunner.success())
  #expect(harness.state.panel.configError?.contains("launchctl failed") == true)
  #expect(harness.state.panel.configMessage == nil)
}
