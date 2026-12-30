import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

@testable import ToolboxLive

@MainActor
@Test func lifecycleRepairTokenFixAndDismissActionsUpdateState() throws {
  let scratch = try Scratch()
  let settings = scratch.settings()
  let harness = makeState(scratch, settings: .success(settings))
  let state = harness.state

  state.manageComponent(.runner, action: .reinstall)
  #expect(
    harness.runner.commands.last
      == ToolboxCommands.manageComponent(settings, component: .runner, action: .reinstall))
  harness.runner.answer(
    ScriptedRunner.success(
      #"{"ok":true,"component":"runner","action":"reinstall","exit_code":0,"summary":"done","stdout":"","stderr":""}"#
    ))
  #expect(state.panel.lifecycleMessage == "done")
  state.clearLifecycleMessage()
  #expect(state.panel.lifecycleMessage == nil)
  harness.runner.answer(ScriptedRunner.success(#"{"ok":true,"checks":[]}"#))
  harness.runner.answer(ScriptedRunner.success())

  state.runDoctorAction("fix_token_permissions")
  #expect(harness.runner.commands.last == ToolboxCommands.fixTokenPermissions(settings))
  harness.runner.answer(
    ScriptedRunner.success(#"{"ok":true,"summary":"Updated token permissions to 0600"}"#))
  #expect(state.panel.lifecycleMessage == "Updated token permissions to 0600")
  harness.runner.answer(ScriptedRunner.success(#"{"ok":true,"checks":[]}"#))

  state.repairSettings()
  #expect(harness.runner.commands.last == ToolboxCommands.repairSettings(settings))
  harness.runner.answer(
    ScriptedRunner.success(#"{"ok":true,"summary":"Repaired settings.json"}"#))
  #expect(
    state.panel.lifecycleMessage
      == "Repaired settings.json. Quit and relaunch Apple Music Toolbox.app to apply the repaired settings."
  )
  harness.runner.answer(ScriptedRunner.success(#"{"ok":true,"checks":[]}"#))

  state.openSystemSettings(.fullDiskAccess)
  #expect(harness.recorder.openedURLs == [SystemSettingsPane.fullDiskAccess.url])

  state.dismissOpenStatusFailure()
  state.dismissRefreshFailure()
  state.dismissSlowRefreshNote()
  state.clearDoctorError()
  state.clearConfigMessage()
  state.clearConfigError()
  state.clearWorkflowError(.tagRefresh)
  state.clearWorkflowResult(.tagRefresh)
}

@MainActor
@Test func repairSettingsWorksWithFallbackWhenSettingsFailedToLoad() throws {
  let scratch = try Scratch()
  let fallback = scratch.settings()
  let broken = makeState(
    scratch,
    settings: .failure(SettingsProblem(text: "settings file format 99 is not supported")),
    repairFallback: { fallback })
  #expect(!broken.state.canRunCommands)
  #expect(broken.state.canRepairSettings)
  broken.state.repairSettings()
  #expect(broken.runner.commands == [ToolboxCommands.repairSettings(fallback)])
  broken.runner.answer(
    ScriptedRunner.success(#"{"ok":true,"summary":"Repaired settings.json atomically"}"#))
  #expect(
    broken.state.panel.lifecycleMessage
      == "Repaired settings.json atomically. Quit and relaunch Apple Music Toolbox.app to apply the repaired settings."
  )

  let unrecoverable = makeState(
    scratch,
    settings: .failure(SettingsProblem(text: "settings file malformed")))
  #expect(!unrecoverable.state.canRepairSettings)
}

@MainActor
@Test func repairFallbackIsInvokedAtMostOnceAcrossReadsAndRepairs() throws {
  @MainActor final class Counter {
    var count = 0
  }

  let scratch = try Scratch()
  let fallback = scratch.settings()

  let fallbackCalls = Counter()
  let broken = makeState(
    scratch,
    settings: .failure(SettingsProblem(text: "settings file format 99 is not supported")),
    repairFallback: {
      fallbackCalls.count += 1
      return fallback
    })
  #expect(broken.state.canRepairSettings)
  #expect(broken.state.canRepairSettings)
  #expect(broken.state.repairCommandSettings == fallback)
  broken.state.repairSettings()
  broken.runner.answer(ScriptedRunner.success(#"{"ok":true,"summary":"Repaired"}"#))
  broken.state.repairSettings()
  #expect(fallbackCalls.count == 1)
  #expect(
    broken.runner.commands == [
      ToolboxCommands.repairSettings(fallback),
      ToolboxCommands.repairSettings(fallback),
    ])

  let nilCalls = Counter()
  let unrecoverable = makeState(
    scratch,
    settings: .failure(SettingsProblem(text: "settings file malformed")),
    repairFallback: {
      nilCalls.count += 1
      return nil
    })
  #expect(!unrecoverable.state.canRepairSettings)
  #expect(!unrecoverable.state.canRepairSettings)
  unrecoverable.state.repairSettings()
  #expect(nilCalls.count == 1)
  #expect(unrecoverable.runner.commands.isEmpty)

  let healthyCalls = Counter()
  let healthy = makeState(
    scratch,
    settings: .success(fallback),
    repairFallback: {
      healthyCalls.count += 1
      return nil
    })
  #expect(healthy.state.canRepairSettings)
  healthy.state.repairSettings()
  #expect(healthyCalls.count == 0)
  #expect(healthy.runner.commands == [ToolboxCommands.repairSettings(fallback)])
}

@MainActor
@Test func repairSettingsFormatsPunctuatedAndEmptySummaries() throws {
  let scratch = try Scratch()
  let settings = scratch.settings()
  let harness = makeState(scratch, settings: .success(settings))
  let state = harness.state

  state.repairSettings()
  harness.runner.answer(
    ScriptedRunner.success(#"{"ok":true,"summary":"Repaired settings.json."}"#))
  #expect(
    state.panel.lifecycleMessage
      == "Repaired settings.json. Quit and relaunch Apple Music Toolbox.app to apply the repaired settings."
  )
  harness.runner.answer(ScriptedRunner.success(#"{"ok":true,"checks":[]}"#))

  state.repairSettings()
  harness.runner.answer(ScriptedRunner.success(#"{"ok":true,"summary":"   "}"#))
  #expect(
    state.panel.lifecycleMessage
      == "Quit and relaunch Apple Music Toolbox.app to apply the repaired settings."
  )
  harness.runner.answer(ScriptedRunner.success(#"{"ok":true,"checks":[]}"#))
}
