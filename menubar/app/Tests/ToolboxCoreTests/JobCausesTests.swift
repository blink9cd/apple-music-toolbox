import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

// A problem that counts files, folders, or plays names each of them, so the tray can tell a
// new one from an old one while the count stays the same or falls.

private func offloaded(_ files: String...) -> JobProblem {
  let text = "\(files.count) offloaded file(s)"
  return problem(text, cause: "offloaded: \(text)", causes: Set(files))
}

private func refused(_ times: String...) -> JobProblem {
  problem(
    "\(times.count) plays the store refused wait in refused", cause: "refused: \(times[0])",
    causes: Set(times))
}

@Test func aFileThatTakesTheAcknowledgedOnesPlaceIsNew() {
  var tray = Tray()
  tray.read(.attention, [offloaded("a", "b")])
  tray.acknowledge()
  tray.read(.attention, [offloaded("a", "b")])
  #expect(tray.row?.isQuiet == true)
  tray.read(.attention, [offloaded("a", "c")])
  #expect(tray.count == "1")
}

@Test func fewerOfTheSameFilesStayQuietUntilAGoneOneReturns() {
  var tray = Tray()
  tray.read(.attention, [offloaded("a", "b", "c")])
  tray.acknowledge()
  tray.restart()
  tray.read(.attention, [offloaded("a", "b")])
  #expect(tray.row?.isQuiet == true)
  // It was seen to be well, so this is another failure of the same file.
  tray.read(.attention, [offloaded("a", "b", "c")])
  #expect(tray.count == "1")
}

@Test func retryingAPlayIsQuietAndANewRefusalShows() {
  var tray = Tray()
  tray.read(.attention, [refused("9", "5")])
  tray.acknowledge()
  tray.read(.attention, [refused("5")])
  #expect(tray.row?.isQuiet == true)
  tray.read(.attention, [refused("12", "5")])
  #expect(tray.count == "1")
}

@Test func aFileThatWasNotLookedAtIsNoRecovery() {
  var tray = Tray()
  let both = offloaded("a", "b")
  tray.read(.attention, [both])
  tray.acknowledge()
  // A folder that could not be listed hides one, or both.
  tray.read(.attention, [offloaded("a")], topics: ["offloaded"])
  tray.read(.attention, [offloaded("a")], slow: true, answeredMinutesAgo: 5)
  tray.read(.attention, [offloaded("b")], unchecked: true)
  tray.read(.healthy, topics: ["offloaded"])
  tray.read(.attention, [both])
  #expect(tray.row?.isQuiet == true)
  // The topic was looked at, and only another one was not.
  tray.read(.attention, [offloaded("a")], topics: ["runner"])
  tray.read(.attention, [both])
  #expect(tray.count == "1")
  tray.acknowledge()
  tray.read(.healthy)
  tray.read(.attention, [offloaded("a")])
  #expect(tray.count == "1")
}

@Test func eachCountIsAcknowledgedByItself() {
  var tray = Tray()
  let folders = problem(
    "1 watched folder(s) excluded from Time Machine",
    cause: "excluded: 1 watched folder(s) excluded from Time Machine", causes: ["a"])
  tray.read(.attention, [offloaded("a")])
  tray.acknowledge()
  tray.read(.attention, [offloaded("a"), folders])
  #expect(tray.row?.active.map(\.causes) == [["a"]])
  #expect(tray.row?.detail == folders.text)
  #expect(tray.row?.acknowledged.count == 1)
  #expect(tray.acknowledgments.stored.keys.sorted() == ["scrobbler: offloaded: "])
}

@Test func causesWithoutATopicGoByTheText() {
  var tray = Tray()
  tray.read(.attention, [problem("2 of them", causes: ["a", "b"])])
  #expect(tray.row?.active.map(\.id) == ["scrobbler: 2 of them"])
}
