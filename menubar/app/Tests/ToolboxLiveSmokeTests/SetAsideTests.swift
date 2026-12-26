import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

@testable import ToolboxLive

private func listJSON(entries: Int, setAside: Int) -> String {
  let entry = """
    {"filename": "a.json", "size_bytes": 2, "listened_at": 1, "artist_name": "A",
     "track_name": "T", "release_name": "", "findings": []}
    """
  let all = Array(repeating: entry, count: entries).joined(separator: ",")
  return """
    {"refused_dir": "/var/tmp/refused", "entries": [\(all)], "set_aside_count": \(setAside),
     "set_aside_dir": "/var/tmp/aside"}
    """
}

@MainActor
@Test func settingAsideAndPuttingBackReloadTheListAndRefresh() throws {
  let scratch = try Scratch()
  let settings = scratch.settings()
  let harness = makeState(scratch, settings: .success(settings))
  let state = harness.state
  state.loadRefused()
  harness.runner.answer(ScriptedRunner.success(listJSON(entries: 1, setAside: 0)))
  #expect(state.panel.setAsideCount == 0)

  state.setAsideRefused(entry: "a.json")
  state.setAsideRefused(entry: "a.json")
  #expect(harness.runner.commands.last == ToolboxCommands.setAside(settings, entry: "a.json"))
  #expect(harness.runner.commands.count == 2)
  #expect(state.panel.movingRefused)
  harness.runner.answer(
    ScriptedRunner.success(#"{"moved": ["a.json"], "failed": [], "set_aside_count": 1}"#))
  #expect(!state.panel.movingRefused)
  #expect(state.panel.refusedMessage == RefusedMove.note(moved: 1, back: false))
  #expect(
    harness.runner.commands.suffix(2) == [
      ToolboxCommands.refusedList(settings), ToolboxCommands.refresh(settings),
    ])
  harness.runner.answer(ScriptedRunner.success(listJSON(entries: 0, setAside: 1)))
  harness.runner.answer(ScriptedRunner.success())
  #expect(state.panel.setAsideCount == 1)
  state.openSetAsideFolder()
  #expect(harness.recorder.openedPaths == ["/var/tmp/aside"])

  state.putBackRefused()
  #expect(harness.runner.commands.last == ToolboxCommands.putBack(settings))
  harness.runner.answer(
    ScriptedRunner.success(#"{"moved": ["a.json"], "failed": [], "set_aside_count": 0}"#))
  #expect(state.panel.refusedMessage == RefusedMove.note(moved: 1, back: true))
}

@MainActor
@Test func aPlayThatWouldNotMoveSaysWhyAndASlowMoveSaysToTryAgain() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  let state = harness.state
  let failed = #"{"moved": [], "failed": [{"filename": "a.json", "error": "no such record"}]}"#
  state.setAsideRefused(entry: nil)
  #expect(
    harness.runner.commands.last == ToolboxCommands.setAside(scratch.settings(), entry: nil))
  harness.runner.answer(.exited(code: 1, output: Data(failed.utf8), errorTail: ""))
  #expect(state.panel.refusedError == "a.json: no such record")
  harness.runner.answer(ScriptedRunner.success(listJSON(entries: 1, setAside: 0)))
  harness.runner.answer(ScriptedRunner.success())

  state.setAsideRefused(entry: nil)
  harness.runner.answer(.exited(code: 75, output: Data(), errorTail: "ERROR: busy"))
  #expect(state.panel.refusedError == RefusedMove.slowNote)
  #expect(!state.panel.movingRefused)
  // Some may have moved before time ran out.
  harness.runner.answer(ScriptedRunner.success(listJSON(entries: 1, setAside: 0)))
  harness.runner.answer(ScriptedRunner.success())

  state.putBackRefused()
  harness.runner.answer(.exited(code: 2, output: Data(), errorTail: "ERROR: a link"))
  #expect(state.panel.refusedError == "ERROR: a link")
}

@MainActor
@Test func aToolThatNamesNoFolderOpensNone() throws {
  let scratch = try Scratch()
  let harness = makeState(scratch, settings: .success(scratch.settings()))
  harness.state.openSetAsideFolder()
  #expect(harness.recorder.openedPaths.isEmpty)
}
