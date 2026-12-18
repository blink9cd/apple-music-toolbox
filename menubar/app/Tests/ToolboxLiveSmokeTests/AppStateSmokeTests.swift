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
  harness.runner.answer(ScriptedRunner.success())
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
