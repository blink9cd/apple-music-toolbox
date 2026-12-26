import Foundation
import Testing
import ToolboxCore

private let settings = ToolboxSettings(
  format: 1, python: "/usr/bin/false", menubarScript: "/tmp/menubar.py", stateFile: "/tmp/s.json",
  statusHTML: "/tmp/s.html", scrobblerLog: "/tmp/err.log", watchPaths: [])

@Test func eachMoveIsOneModeOfTheTraysTool() {
  #expect(
    ToolboxCommands.setAside(settings, entry: "a.json").arguments == [
      "/tmp/menubar.py", "--mode", "refused-set-aside", "--entry=a.json",
    ])
  // A name that starts with a dash would otherwise read as an option.
  for command in [ToolboxCommands.setAside, ToolboxCommands.refusedRetry] {
    #expect(command(settings, "-x.json").arguments.last == "--entry=-x.json")
  }
  #expect(ToolboxCommands.setAside(settings, entry: nil).arguments.last == "--all")
  #expect(
    ToolboxCommands.putBack(settings).arguments == [
      "/tmp/menubar.py", "--mode", "refused-put-back", "--all",
    ])
  #expect(
    ToolboxCommands.putBack(settings, entry: "a.json").arguments == [
      "/tmp/menubar.py", "--mode", "refused-put-back", "--entry=a.json",
    ])
  #expect(
    ToolboxCommands.putBack(settings, entry: "-x.json").arguments.last == "--entry=-x.json")
}

@Test func aMoveIsWordedWithWhenItsRowClears() {
  #expect(RefusedMove.note(moved: 0, back: false) == "No refused play to move.")
  #expect(RefusedMove.note(moved: 1, back: false).hasPrefix("Set 1 play aside."))
  #expect(RefusedMove.note(moved: 2, back: false).contains("within a minute"))
  #expect(RefusedMove.note(moved: 2, back: true).hasPrefix("Put 2 plays back."))
  #expect(RefusedMove.count(1) == "1 play set aside, kept but not counted")
  #expect(RefusedMove.count(3) == "3 plays set aside, kept but not counted")
}

@Test func aListFromAnOlderToolSaysNothingOfPlaysSetAside() throws {
  let old = Data(#"{"refused_dir": "/tmp/refused", "entries": []}"#.utf8)
  let list = try ToolboxDecoders.decodeRefusedList(old)
  #expect(list.setAsideCount == nil)
  #expect(list.setAsideDir == nil)
}
