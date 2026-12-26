import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

@testable import ToolboxLive

private let backup = ToolboxSettings.backupLabel
@MainActor private let key = AppState.kickstartKey(ToolboxSettings.backupLabel)

/// A state file whose one job, the backup check, says `line`, generated at `minute` past four.
private func stateJSON(_ line: String, minute: Int = 0) -> String {
  """
  {"format": 1, "generated_at": "2026-12-13T15:5\(minute):00Z",
   "runner": {"installed": true, "healthy": true, "summary": "ready"},
   "jobs": [{"id": "backup_check", "title": "Backup Check", "label": "\(backup)",
     "kind": "scheduled", "installed": true, "verdict": "attention", "summary": "\(line)",
     "reasons": ["\(line)"]}]}
  """
}

@MainActor private func launchd(_ state: String, exit code: Int = 0) -> CommandOutcome {
  ScriptedRunner.success("x = {\n\tstate = \(state)\n\tlast exit code = \(code)\n}\n")
}

@MainActor
@Test func aRunLastsUntilLaunchdSaysItEndedThenRefreshes() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  let state = harness.state
  let watch = JobRun.command(uid: testUID, label: backup)
  let refresh = ToolboxCommands.refresh(scratch.settings())
  state.kickstart(label: backup)
  state.kickstart(label: backup)
  #expect(harness.runner.commands == [ToolboxCommands.kickstart(scratch.settings(), label: backup)])
  harness.runner.answer(ScriptedRunner.success())
  // An unclear answer is no ending, and neither is one that says it runs.
  for answer in [launchd("spawn scheduled"), launchd("running"), .timedOut] {
    #expect(harness.runner.commands.last == watch)
    harness.runner.answer(answer)
    #expect(state.pending.contains(key))
    #expect(harness.clock.fireOnce() == 1)
  }
  harness.runner.answer(launchd("not running", exit: 1))
  #expect(!state.pending.contains(key))
  #expect(state.failures[key] == JobRun.note(.exit(1), job: "backup_check", startConfirmed: true))
  #expect(harness.runner.commands.last == refresh)
  #expect(harness.clock.fireOnce() == 0)
  state.clearFailure(key)
  #expect(state.failures[key] == nil)
}

@MainActor
@Test func aRunThatEndsDuringARefreshIsCollectedAfterIt() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  let refresh = ToolboxCommands.refresh(scratch.settings())
  harness.state.kickstart(label: backup)
  harness.runner.answer(ScriptedRunner.success())
  harness.state.refreshNow()
  harness.runner.answer(launchd("not running"))
  #expect(harness.runner.commands.filter { $0 == refresh }.count == 1)
  harness.runner.answer(ScriptedRunner.success())
  #expect(harness.runner.commands.filter { $0 == refresh }.count == 2)
  harness.runner.answer(ScriptedRunner.success())
  #expect(harness.runner.commands.filter { $0 == refresh }.count == 2)
  #expect(harness.state.failures.isEmpty)
}

@MainActor
@Test func aRunThatFailsToStartSaysSoAndASlowStartIsFollowed() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  let state = harness.state
  state.kickstart(label: backup)
  harness.runner.answer(.exited(code: 1, output: Data(), errorTail: "ERROR: no service"))
  #expect(state.failures[key] == "ERROR: no service")
  #expect(!state.pending.contains(key))

  state.kickstart(label: backup)
  #expect(state.failures[key] == nil)
  harness.runner.answer(.exited(code: 75, output: Data(), errorTail: "timed out"))
  #expect(state.pending.contains(key))
  harness.runner.answer(launchd("not running"))
  #expect(state.failures[key] == JobRun.startUnconfirmed)
  harness.runner.answer(ScriptedRunner.success())
  // Seen running, it did start.
  state.kickstart(label: backup)
  harness.runner.answer(.timedOut)
  harness.runner.answer(launchd("running"))
  harness.clock.fireOnce()
  harness.runner.answer(launchd("not running"))
  #expect(state.failures[key] == nil)
}

@MainActor
@Test func launchdSayingNothingForMinutesEndsTheWaitWithANote() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  harness.state.kickstart(label: backup)
  harness.runner.answer(ScriptedRunner.success())
  harness.runner.answer(.timedOut)
  harness.clock.now += JobRun.unclearLimitSeconds
  harness.clock.fireOnce()
  harness.runner.answer(.timedOut)
  #expect(!harness.state.pending.contains(key))
  #expect(harness.state.failures[key] == JobRun.lostTrack)
}

@MainActor
@Test func acknowledgingQuietsARowUntilTheNextFailedRunAndSurvivesARestart() throws {
  let scratch = try Scratch()
  let line = "attention: 2 offloaded file(s); finished 2026-12-12T07:30:10Z"
  try scratch.write(stateJSON(line), to: scratch.stateFilePath)
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  let state = harness.state
  let row = try #require(state.menu.jobs.first)
  #expect(state.bar == BarState(count: "1", dot: .attention))
  state.acknowledge(row)
  #expect(state.bar == BarState(count: nil, dot: nil))
  state.undoAcknowledge(try #require(state.menu.jobs.first))
  #expect(state.bar == BarState(count: "1", dot: .attention))
  state.acknowledgeAll()
  #expect(state.menu.jobs.first?.isQuiet == true)

  let again = makeState(
    scratch, settings: .success(scratch.settings()), acknowledgments: harness.acknowledgments)
  #expect(again.state.bar == BarState(count: nil, dot: nil))
  let next = line.replacingOccurrences(of: "12-12", with: "12-13")
  try scratch.write(stateJSON(next, minute: 5), to: scratch.stateFilePath)
  again.state.reload()
  #expect(again.state.bar == BarState(count: "1", dot: .attention))
}
