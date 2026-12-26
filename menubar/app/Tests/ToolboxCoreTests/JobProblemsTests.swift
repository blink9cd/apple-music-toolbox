import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

// Every line below is in the words of the tool that writes it, with invented figures.

private let heartbeat = "no heartbeat since 1797177000"

@Test func anAcknowledgedRowIsQuietInPlaceAndUndoBringsItBack() {
  var tray = Tray()
  tray.read(.attention, [problem("the app's heartbeat is 200 s old", cause: heartbeat)])
  #expect(tray.count == "1")
  tray.acknowledge()
  tray.read(.attention, [problem("the app's heartbeat is 500 s old", cause: heartbeat)])
  #expect(tray.menu?.jobs.count == 1)
  #expect(tray.row?.isQuiet == true)
  #expect(tray.row?.light == .attention)
  #expect(tray.menu?.bar == BarState(count: nil, dot: nil))
  #expect(tray.menu?.badge == "Acknowledged (1)")
  var undone = tray.acknowledgments
  for problem in tray.row?.acknowledged ?? [] { undone.undo(problem.id) }
  #expect(undone.isEmpty)
}

@Test func aNewFailureIsNeverHidden() {
  let cases: [(JobProblem, JobProblem)] = [
    (
      problem("the app's heartbeat is 200 s old", cause: heartbeat),
      problem("the app's heartbeat is 200 s old", cause: "no heartbeat since 1797177300")
    ),
    (
      problem("2 plays the store refused wait in refused", cause: "refused at 5"),
      problem("2 plays the store refused wait in refused", cause: "refused at 9")
    ),
    (
      problem("attention: 2 offloaded file(s); finished 2026-12-12T07:30:10Z"),
      problem("attention: 2 offloaded file(s); finished 2026-12-13T07:30:10Z")
    ),
    (
      problem("last check, 2026-12-08T07:30:10Z, is 5d old (max 2d)"),
      problem("last check, 2026-12-09T07:30:10Z, is 5d old (max 2d)")
    ),
    (
      problem("latest snapshot 2026-12-01 is 9d old (max 7d)"),
      problem("latest snapshot 2026-12-04 is 9d old (max 7d)")
    ),
    (problem("the agent is disabled, not loaded"), problem("no snapshots found")),
    (problem("no snapshots found"), problem("no snapshots found", .failed)),
  ]
  for (old, new) in cases {
    var tray = Tray()
    tray.read(.attention, [old])
    tray.acknowledge()
    tray.read(.attention, [new])
    #expect(tray.row?.isQuiet == false, "\(new.text)")
    #expect(tray.count == "1")
  }
}

@Test func theSameFailureStaysQuietThroughAgesRestartsAndSlowAnswers() {
  var tray = Tray()
  tray.read(.attention, summary: "latest snapshot 2026-12-01 is 9d old (max 7d)")
  tray.acknowledge()
  let later = "latest snapshot 2026-12-01 is 10d old (max 7d)"
  tray.read(.attention, summary: later, reasons: [later])
  #expect(tray.row?.isQuiet == true)
  tray.restart()
  tray.read(.attention, summary: later, slow: true, answeredMinutesAgo: 5)
  #expect(tray.row?.detail.hasPrefix("As of ") == true)
  #expect(tray.row?.isQuiet == true)
  // A tray that cannot read its file, or has none yet, forgets nothing.
  tray.take(.unreadable("state file malformed"))
  tray.take(.missing)
  tray.read(.attention, summary: later)
  #expect(tray.row?.isQuiet == true)
}

@Test func aFailureThatRecoveredIsANewOneNextTime() {
  var tray = Tray()
  tray.read(.attention, summary: "no snapshots found")
  tray.acknowledge()
  tray.read(.healthy)
  #expect(tray.acknowledgments.isEmpty)
  tray.read(.attention, summary: "no snapshots found")
  #expect(tray.count == "1")
}

@Test func aSecondReasonShowsAloneAndLeavesTheFirstAcknowledged() {
  var tray = Tray()
  let denied = problem("Automation of Music is denied")
  let beat = problem("the app's heartbeat is 200 s old", cause: heartbeat)
  tray.read(.attention, [denied])
  tray.acknowledge()
  tray.read(.attention, [denied, beat])
  #expect(tray.row?.detail == beat.text)
  #expect(tray.row?.active.count == 1)
  #expect(tray.row?.acknowledged.count == 1)
  #expect(tray.count == "1")
  tray.read(.attention, [denied])
  #expect(tray.row?.isQuiet == true)
}

@Test func aCheckThatRanOutOfTimeIsNoRecovery() {
  var tray = Tray()
  let denied = problem("Automation of Music is denied")
  let agent = problem("the agent is disabled, not loaded")
  tray.read(.attention, [denied, agent])
  tray.acknowledge()
  tray.read(.attention, [agent], unchecked: true)
  tray.read(.attention, [denied, agent])
  #expect(tray.row?.isQuiet == true)
  tray.read(.attention, [agent])
  tray.read(.attention, [denied, agent])
  #expect(tray.row?.active.count == 1)
}

@Test func anHourWithoutAnAnswerIsAProblemOfItsOwn() {
  var tray = Tray()
  let beat = problem("the app's heartbeat is 200 s old", cause: heartbeat)
  tray.read(.attention, [beat])
  tray.acknowledge()
  for ago in stride(from: 5.0, through: 60, by: 5) {
    tray.read(.attention, [beat], slow: true, answeredMinutesAgo: ago)
  }
  #expect(tray.row?.active.count == 1)
  #expect(tray.row?.acknowledged.count == 1)
  #expect(tray.row?.detail.hasPrefix("No answer since ") == true)
  tray.acknowledge()
  tray.read(.attention, [beat], slow: true, answeredMinutesAgo: 65)
  #expect(tray.row?.isQuiet == true)
  tray.read(.attention, [beat])
  #expect(tray.row?.isQuiet == true)
}

@Test func aJobThatNeverAnsweredIsAProblemOnlyOnceOverdue() {
  var tray = Tray()
  tray.read(.notInstalled, slow: true, answeredMinutesAgo: nil)
  #expect(tray.row?.light == .waiting)
  #expect(tray.row?.active.isEmpty == true)
  for _ in 0..<12 { tray.read(.notInstalled, slow: true, answeredMinutesAgo: nil) }
  #expect(tray.count == "1")
  tray.acknowledge()
  tray.read(.notInstalled, slow: true, answeredMinutesAgo: nil)
  #expect(tray.row?.isQuiet == true)
}

@Test func aSwitchedOffJobKeepsWhatWasAcknowledged() {
  var tray = Tray()
  tray.read(.attention, summary: "no snapshots found")
  tray.acknowledge()
  tray.disabled = ["local.a": true]
  tray.read(.attention, summary: "no snapshots found")
  #expect(tray.row?.isQuiet == false)
  #expect(tray.row?.active.isEmpty == true)
  tray.disabled = [:]
  tray.read(.attention, summary: "no snapshots found")
  #expect(tray.row?.isQuiet == true)
}

@Test func aReasonThatIsOnlyAnAgeKeepsItsText() {
  var tray = Tray()
  tray.read(.attention, summary: "9 days old")
  tray.acknowledge()
  #expect(tray.acknowledgments.stored.keys.first == "scrobbler: 9 days old")
}

@Test func problemsAreReadFromTheStateFileAndDamagedOnesDropped() {
  let json = """
    {"format": 1, "generated_at": "2026-12-13T16:00:00Z",
     "runner": {"installed": true, "healthy": true, "summary": "ready"},
     "jobs": [{"id": "scrobbler", "title": "Scrobbler", "label": "local.a", "kind": "daemon",
       "installed": true, "verdict": "error", "summary": "a", "reasons": ["a", "b"],
       "unchecked": true, "unchecked_topics": ["send"], "problems": [
         {"text": "a", "verdict": "attention", "cause": "run 1"},
         {"text": "b", "verdict": "error"},
         {"text": "2 of them", "verdict": "attention", "cause": "t: 2", "causes": ["x", "y"]},
         {"text": "c", "verdict": "some later word"}]}]}
    """
  guard case .loaded(let state) = ToolboxState.read(.data(Data(json.utf8))) else {
    Issue.record("the state must load")
    return
  }
  #expect(
    state.jobs[0].problems == [
      problem("a", cause: "run 1"), problem("b", .failed),
      problem("2 of them", cause: "t: 2", causes: ["x", "y"]),
    ])
  #expect(state.jobs[0].unchecked)
  #expect(state.jobs[0].uncheckedTopics == ["send"])
}

@Test func aTopicThatWasNotCheckedIsNoRecovery() {
  // The scrobbler forgets its refused token when it restarts, and says so.
  var tray = Tray()
  let refused = problem("Last.fm refused the token", cause: "send: token refused")
  let queue = problem("1 play waits", cause: "queue: stuck since 1797170000")
  tray.read(.attention, [refused, queue])
  tray.acknowledge()
  tray.read(.healthy, topics: ["send"])
  tray.restart()
  tray.read(.attention, [refused, queue], topics: ["automation"])
  // The queue was looked at and had moved, so that one is new; the token is not.
  #expect(tray.row?.active.map(\.cause) == ["queue: stuck since 1797170000"])
  // A send that worked is recovery, and a topic's name inside another's is not that topic.
  tray.read(.healthy, topics: ["sen", "end"])
  tray.read(.attention, [refused])
  #expect(tray.count == "1")
}

@Test func aStaleFileIsNoRecovery() {
  var tray = Tray()
  tray.read(.attention, summary: "no snapshots found")
  tray.acknowledge()
  tray.refreshFailed = true
  tray.read(.healthy, fileMinutesAgo: 90)
  #expect(tray.menu?.isStale == true)
  tray.refreshFailed = false
  tray.read(.attention, summary: "no snapshots found")
  #expect(tray.row?.isQuiet == true)
}

@Test func aRowSaysHowManyProblemsOneClickTakes() {
  var tray = Tray()
  let all = ["the agent is disabled, not loaded", "no snapshots found", "1 play waits"]
  tray.read(.attention, all.map { problem($0) }, reasons: all)
  #expect(tray.row?.active.count == 3)
  #expect(tray.row?.detail == "the agent is disabled, not loaded, and 2 more")
  #expect(tray.row?.help == all.joined(separator: "\n"))
  tray.acknowledge()
  #expect(tray.row?.active.count == 3, "the menu is drawn again by the next read")
  tray.read(.attention, all.map { problem($0) }, reasons: all)
  // Undo takes them all back, so the quiet row says so too.
  #expect(tray.row?.detail == "the agent is disabled, not loaded, and 2 more")
  let new = problem("a fault of its own", .failed)
  tray.read(.error, all.map { problem($0) } + [new], reasons: all + [new.text])
  #expect(tray.row?.detail == new.text)
  #expect(tray.row?.light == .failed)
}

@Test func anOverdueRowSaysSoTooAndNamesEveryProblemInItsHelp() {
  var tray = Tray()
  let pair = ["no snapshots found", "1 play waits"]
  for ago in stride(from: 0.0, through: 60, by: 5) {
    tray.read(
      .attention, pair.map { problem($0) }, reasons: pair, slow: ago > 0,
      answeredMinutesAgo: ago)
    if ago == 5 { #expect(tray.row?.detail == "As of 4:05 PM: no snapshots found, and 1 more") }
  }
  #expect(tray.row?.active.count == 3)
  #expect(tray.row?.detail == "No answer since 4:05 PM, and 2 more")
  #expect(tray.row?.help == (["No answer for over an hour"] + pair).joined(separator: "\n"))
}

@Test func aLongFirstProblemLeavesRoomForTheCount() {
  var tray = Tray()
  let long = String(repeating: "word ", count: 60)
  tray.read(.attention, [problem(long)])
  #expect(tray.row?.detail == long)
  tray.read(.attention, [problem(long), problem("another")])
  let detail = tray.row?.detail ?? ""
  #expect(detail.hasSuffix("…, and 1 more"))
  #expect(detail.count < 100)
  #expect(tray.row?.help == "\(long)\nanother")
}

@Test func runnerUncheckedTopicKeepsAcknowledgedSignatureFailure() {
  let now = Date(timeIntervalSince1970: 1_797_177_600)
  var utc = Calendar(identifier: .gregorian)
  utc.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
  let sig = JobProblem(
    text: "the app fails codesign --verify --strict (exit 1)",
    light: .attention,
    cause: "runner: the app fails codesign --verify --strict (exit 1)")
  let legacy = JobProblem(
    text: "an earlier copy remains",
    light: .attention,
    cause: "runner: an earlier copy remains")

  func input(_ runner: RunnerSnapshot, acks: Acknowledgments) -> MenuInput {
    var watch = StateWatch()
    let state = ToolboxState(format: 1, generatedAt: now, runner: runner, jobs: [])
    return MenuInput(
      state: watch.read(.loaded(state), at: 0),
      disabledLabels: [:],
      now: now,
      calendar: utc,
      version: "0.1.0",
      refreshing: false,
      refreshFailed: false,
      canRunCommands: true,
      acknowledgments: acks)
  }

  var acks = Acknowledgments()
  let first = MenuModel.build(
    input(
      RunnerSnapshot(
        installed: true, healthy: false, summary: sig.text, appPath: nil,
        reasons: [sig.text], problems: [sig]),
      acks: acks))
  for problem in first.runner?.active ?? [] { acks.acknowledge(problem) }
  #expect(acks.stored.count == 1)

  let lateWithLegacy = input(
    RunnerSnapshot(
      installed: true, healthy: false, summary: legacy.text, appPath: nil,
      reasons: [legacy.text], problems: [legacy], uncheckedTopics: ["runner"]),
    acks: acks)
  acks.reconcile(with: lateWithLegacy)
  #expect(acks.stored.count == 1)

  let recovered = input(
    RunnerSnapshot(installed: true, healthy: true, summary: "Ready", appPath: nil),
    acks: acks)
  acks.reconcile(with: recovered)
  #expect(acks.isEmpty)
}

@Test func runnerCheckedTopicRecoversResolvedProblemAndTracksWholeCauses() {
  let now = Date(timeIntervalSince1970: 1_797_177_600)
  var utc = Calendar(identifier: .gregorian)
  utc.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
  let counted = JobProblem(
    text: "2 signing checks failed",
    light: .attention,
    cause: "runner: 2 checks",
    causes: ["check-a", "check-b"])
  let other = JobProblem(
    text: "an earlier copy remains",
    light: .attention,
    cause: "legacy: copy")

  func menuAndInput(_ runner: RunnerSnapshot, acks: Acknowledgments) -> (Menu, MenuInput) {
    var watch = StateWatch()
    let state = ToolboxState(format: 1, generatedAt: now, runner: runner, jobs: [])
    let input = MenuInput(
      state: watch.read(.loaded(state), at: 0),
      disabledLabels: [:],
      now: now,
      calendar: utc,
      version: "0.1.0",
      refreshing: false,
      refreshFailed: false,
      canRunCommands: true,
      acknowledgments: acks)
    return (MenuModel.build(input), input)
  }

  // Current runner with checked topics does not need to remember causes.
  var acks = Acknowledgments()
  let (currentMenu, _) = menuAndInput(
    RunnerSnapshot(
      installed: true, healthy: false, summary: counted.text, appPath: nil,
      problems: [counted]),
    acks: acks)
  #expect(currentMenu.runner?.active.first?.remembersCauses == false)
  for problem in currentMenu.runner?.active ?? [] { acks.acknowledge(problem) }

  // Held (slow) runner is not a whole answer, so it remembers causes.
  let (heldMenu, _) = menuAndInput(
    RunnerSnapshot(
      installed: true, healthy: false, summary: counted.text, appPath: nil,
      slow: true, answeredAt: now.addingTimeInterval(-300), problems: [counted]),
    acks: Acknowledgments())
  #expect(heldMenu.runner?.active.first?.remembersCauses == true)

  // When runner reports a different active problem with all topics checked, the old one recovers.
  let (_, nextInput) = menuAndInput(
    RunnerSnapshot(
      installed: true, healthy: false, summary: other.text, appPath: nil,
      problems: [other]),
    acks: acks)
  acks.reconcile(with: nextInput)
  #expect(acks.isEmpty)
}
