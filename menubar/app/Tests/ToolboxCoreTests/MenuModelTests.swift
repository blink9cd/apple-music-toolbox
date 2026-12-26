import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

private let baseNow = Date(timeIntervalSince1970: 1_797_177_600)  // 2026-12-13T16:00:00Z

private var utcCalendar: Calendar {
  var calendar = Calendar(identifier: .gregorian)
  calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
  return calendar
}

private func makeJob(
  id: String,
  title: String,
  label: String,
  kind: JobKind = .scheduled,
  installed: Bool = true,
  verdict: JobVerdict = .healthy,
  summary: String = "Healthy",
  reasons: [String] = [],
  lastActivityAt: Date? = baseNow.addingTimeInterval(-60),
  slow: Bool = false,
  answeredAt: Date? = nil
) -> JobSnapshot {
  JobSnapshot(
    id: id,
    title: title,
    label: label,
    kind: kind,
    installed: installed,
    verdict: verdict,
    summary: summary,
    reasons: reasons,
    lastActivityAt: lastActivityAt,
    schedule: nil,
    logPath: nil,
    slow: slow,
    answeredAt: answeredAt)
}

private func makeState(
  generatedAt: Date = baseNow.addingTimeInterval(-30),
  jobs: [JobSnapshot]
) -> ToolboxState {
  ToolboxState(
    format: 1,
    generatedAt: generatedAt,
    runner: RunnerSnapshot(installed: true, healthy: true, summary: "Ready", appPath: nil),
    jobs: jobs)
}

/// The menu for one read of `load` by a tray that has just started.
private func build(
  load: StateLoad<ToolboxState>, disabled: [String: Bool] = [:], refreshing: Bool = false,
  refreshFailed: Bool = false, canRunCommands: Bool = true
) -> Menu {
  var watch = StateWatch()
  return build(
    standing: watch.read(load, at: 0), disabled: disabled, refreshing: refreshing,
    refreshFailed: refreshFailed, canRunCommands: canRunCommands)
}

private func build(
  _ state: ToolboxState, disabled: [String: Bool] = [:], refreshing: Bool = false
) -> Menu {
  build(load: .loaded(state), disabled: disabled, refreshing: refreshing)
}

private func build(
  standing: StateStanding, disabled: [String: Bool] = [:], refreshing: Bool = false,
  refreshFailed: Bool = false, canRunCommands: Bool = true
) -> Menu {
  MenuModel.build(
    MenuInput(
      state: standing, disabledLabels: disabled, now: baseNow, calendar: utcCalendar,
      version: "0.1.0", refreshing: refreshing, refreshFailed: refreshFailed,
      canRunCommands: canRunCommands))
}

@Test func allHealthyProducesQuietMenuBar() {
  let state = makeState(jobs: [
    makeJob(id: "scrobbler", title: "Scrobbler", label: "local.a", kind: .daemon),
    makeJob(id: "curation", title: "Curation Export", label: "local.b"),
    makeJob(id: "backup", title: "Backup Check", label: "local.c"),
  ])
  let menu = build(state)
  #expect(menu.bar == BarState(count: nil, dot: nil))
  #expect(menu.badge == "Healthy")
  #expect(menu.barSpoken == "Apple Music Toolbox: Healthy")
  #expect(menu.jobs.count == 3)
  #expect(menu.jobs.allSatisfy { $0.light == .good })
  #expect(menu.installedScheduledJobs.count == 2)
  #expect(menu.installedJobs.count == 3)
  #expect(!menu.isStale)
}

@Test func uninstalledAndDisabledJobsNeverRaiseDotOrProblemCount() {
  let state = makeState(jobs: [
    makeJob(
      id: "scrobbler", title: "Scrobbler", label: "local.a", kind: .daemon,
      installed: false, verdict: .error, summary: "ignored"),
    makeJob(
      id: "curation", title: "Curation Export", label: "local.b",
      installed: true, verdict: .notInstalled, summary: "ignored"),
    makeJob(
      id: "backup", title: "Backup Check", label: "local.c",
      installed: true, verdict: .error, summary: "Disabled job"),
  ])
  let menu = build(state, disabled: ["local.c": true])
  #expect(menu.bar == BarState(count: nil, dot: nil))
  #expect(menu.jobs[0].light == .unknown)
  #expect(menu.jobs[0].detail == "Not installed")
  #expect(menu.jobs[1].light == .unknown)
  #expect(menu.jobs[1].detail == "Not installed")
  #expect(menu.jobs[2].light == .off)
  #expect(menu.jobs[2].detail == "Off")
  #expect(menu.installedScheduledJobs.count == 1)
}

@Test func zeroInstalledJobsProducesQuietMenuBar() {
  let job = makeJob(
    id: "scrobbler", title: "Scrobbler", label: "local.a", kind: .daemon,
    installed: false, verdict: .notInstalled)
  let state = makeState(jobs: [job])
  let menu = build(state)
  #expect(menu.bar == BarState(count: nil, dot: nil))
  #expect(menu.badge == "No jobs installed")
}

@Test func attentionAndErrorJobsSetDotAndCount() {
  let attentionJob = makeJob(
    id: "curation", title: "Curation Export", label: "local.b",
    verdict: .attention, summary: "Snapshot is old", reasons: ["2 days old"])
  let attentionState = makeState(jobs: [attentionJob])
  let attentionMenu = build(attentionState)
  #expect(attentionMenu.bar == BarState(count: "1", dot: .attention))
  #expect(attentionMenu.badge == "1 issue")
  #expect(attentionMenu.acknowledgeable == 1 && !attentionMenu.offersAcknowledgeAll)
  #expect(attentionMenu.jobs[0].light == .attention)
  #expect(attentionMenu.jobs[0].help == "2 days old")

  let errorState = makeState(jobs: [
    makeJob(
      id: "curation", title: "Curation Export", label: "local.b",
      verdict: .attention, summary: "Old"),
    makeJob(
      id: "backup", title: "Backup Check", label: "local.c",
      verdict: .error, summary: "Failed", reasons: ["tmutil timed out", "retry needed"]),
  ])
  let errorMenu = build(errorState)
  #expect(errorMenu.bar == BarState(count: "2", dot: .failed))
  #expect(errorMenu.badge == "2 issues")
  #expect(errorMenu.acknowledgeable == 2 && errorMenu.offersAcknowledgeAll)
  #expect(errorMenu.jobs[1].light == .failed)
  #expect(errorMenu.jobs[1].help == "tmutil timed out\nretry needed")
}

@Test func aStateIsStaleAfterAnHourAwakeNotAfterANightAsleep() {
  let nightOld = makeState(
    generatedAt: baseNow.addingTimeInterval(-36_000),
    jobs: [makeJob(id: "scrobbler", title: "Scrobbler", label: "local.a", kind: .daemon)])
  var watch = StateWatch()
  _ = watch.read(.loaded(nightOld), at: 0)
  let early = build(standing: watch.read(.loaded(nightOld), at: 3599))
  #expect(early.bar == BarState(count: nil, dot: nil))
  #expect(!early.isStale)

  let late = watch.read(.loaded(nightOld), at: 3600)
  #expect(build(standing: late).bar == BarState(count: nil, dot: .attention))
  #expect(build(standing: late).badge == "Stale")
  #expect(build(standing: late).isStale)
  #expect(build(standing: late, refreshing: true).badge == "Refreshing…")
}

@Test func anOldStateNothingWillReplaceIsStaleAtOnce() {
  let old = StateLoad.loaded(makeState(generatedAt: baseNow.addingTimeInterval(-3601), jobs: []))
  #expect(!build(load: old).isStale)
  #expect(build(load: old, refreshFailed: true).isStale)
  #expect(build(load: old, canRunCommands: false).isStale)
  let recent = StateLoad.loaded(makeState(jobs: []))
  #expect(!build(load: recent, refreshFailed: true).isStale)
}

@Test func aMissingStateIsWaitingUntilItIsOverdueOrCannotCome() {
  let first = build(load: .missing)
  #expect(first.bar == BarState(count: nil, dot: nil))
  #expect(first.badge == "Waiting for the first status")
  #expect(first.jobs.isEmpty)
  #expect(build(load: .missing, refreshing: true).badge == "Refreshing…")

  var watch = StateWatch()
  _ = watch.read(.missing, at: 0)
  let overdue = build(standing: watch.read(.missing, at: 3600))
  for menu in [
    overdue, build(load: .missing, refreshFailed: true),
    build(load: .missing, canRunCommands: false),
  ] {
    #expect(menu.bar == BarState(count: nil, dot: .attention))
    #expect(menu.badge == "No state yet")
  }
}

@Test func anUnreadableStateFailsAtOnce() {
  let menu = build(load: .unreadable("state file malformed"))
  #expect(menu.bar == BarState(count: nil, dot: .failed))
  #expect(menu.badge == "State unreadable")
  #expect(menu.stateProblem == "state file malformed")
}

@Test func aSlowJobIsQuietThenOrangeAfterAnHour() {
  let waiting = makeJob(
    id: "curation", title: "Curation Export", label: "local.b", verdict: .notInstalled,
    slow: true)
  let state = StateLoad.loaded(makeState(jobs: [waiting]))
  var watch = StateWatch()
  let quiet = build(standing: watch.read(state, at: 0))
  #expect(quiet.jobs[0].light == .waiting)
  #expect(quiet.bar == BarState(count: nil, dot: nil))
  #expect(quiet.badge == "Waiting for an answer")
  #expect(quiet.installedScheduledJobs.count == 1)

  let overdue = watch.read(state, at: 3600)
  #expect(build(standing: overdue).jobs[0].light == .attention)
  #expect(build(standing: overdue).bar == BarState(count: "1", dot: .attention))
  // Switched off, nobody is waiting for it.
  #expect(build(standing: overdue, disabled: ["local.b": true]).jobs[0].light == .off)
}

@Test func aHeldFailureKeepsItsColorCountAndReasons() {
  let answered = baseNow.addingTimeInterval(-1800)
  let failed = makeJob(
    id: "backup", title: "Backup Check", label: "local.c", verdict: .error,
    summary: "disk missing", reasons: ["disk missing"], slow: true, answeredAt: answered)
  let menu = build(makeState(jobs: [failed]))
  #expect(menu.jobs[0].light == .failed)
  #expect(menu.bar == BarState(count: "1", dot: .failed))
  #expect(menu.jobs[0].detail == "As of 3:30 PM: disk missing")
  #expect(menu.jobs[0].help == "disk missing\nSlow to answer; last answer 3:30 PM")
}

@Test func aSlowHealthyJobHasANoteAndNoProblem() {
  let slow = makeJob(
    id: "backup", title: "Backup Check", label: "local.c", slow: true,
    answeredAt: baseNow.addingTimeInterval(-1800))
  let menu = build(makeState(jobs: [slow]))
  #expect(menu.jobs[0].light == .good)
  #expect(menu.bar == BarState(count: nil, dot: nil))
  #expect(menu.jobs[0].help == "Slow to answer; last answer 3:30 PM")
  let face = ProbeFace.of(
    Standing.held(slow, ageSeconds: 1800), now: baseNow, calendar: utcCalendar)
  // The window draws the reasons in orange, so the note must not be one of them.
  #expect(face.reasons.isEmpty)
  #expect(face.slowNote == "Slow to answer; last answer 3:30 PM")
}

@Test func runnerRowFormatsLeadAndAdditionalProblemCount() {
  let answered = baseNow.addingTimeInterval(-1800)
  let runner = RunnerSnapshot(
    installed: true,
    healthy: false,
    summary: "signature fails",
    appPath: nil,
    slow: true,
    answeredAt: answered,
    reasons: ["signature fails", "earlier copy remains"])
  let state = ToolboxState(format: 1, generatedAt: baseNow, runner: runner, jobs: [])
  var watch = StateWatch()
  let held = build(standing: watch.read(.loaded(state), at: 0))
  #expect(held.runner?.detail == "As of 3:30 PM: signature fails, and 1 more")
  let overdue = build(standing: watch.read(.loaded(state), at: 3600))
  #expect(overdue.runner?.detail == "No answer since 3:30 PM, and 2 more")
}

@Test func runnerWaitingThenOverdueWithoutPriorAnswerUsesFaceDetail() {
  let runner = RunnerSnapshot(
    installed: true, healthy: true, summary: "Waiting", appPath: nil, slow: true, answeredAt: nil)
  let state = ToolboxState(format: 1, generatedAt: baseNow, runner: runner, jobs: [])
  var watch = StateWatch()
  let waiting = build(standing: watch.read(.loaded(state), at: 0))
  #expect(waiting.runner?.light == .waiting)
  #expect(waiting.runner?.active.isEmpty == true)

  let overdue = build(standing: watch.read(.loaded(state), at: 3600))
  #expect(overdue.runner?.light == .attention)
  #expect(overdue.runner?.active.count == 1)
  #expect(overdue.runner?.detail == "No answer for over an hour")
}

@Test func acknowledgedRunnerProblemRendersQuietRow() {
  let runner = RunnerSnapshot(
    installed: true, healthy: false, summary: "signature fails", appPath: nil)
  let state = ToolboxState(format: 1, generatedAt: baseNow, runner: runner, jobs: [])
  var watch = StateWatch()
  let standing = watch.read(.loaded(state), at: 0)
  let initial = build(standing: standing)
  var acks = Acknowledgments()
  for problem in initial.runner?.active ?? [] { acks.acknowledge(problem) }

  let quiet = MenuModel.build(
    MenuInput(
      state: standing, disabledLabels: [:], now: baseNow, calendar: utcCalendar,
      version: "0.1.0", refreshing: false, refreshFailed: false, canRunCommands: true,
      acknowledgments: acks))
  #expect(quiet.runner?.isQuiet == true)
  #expect(quiet.runner?.acknowledged.count == 1)
  #expect(quiet.runner?.detail == "signature fails")
  #expect(quiet.bar == BarState(count: nil, dot: nil))
}

@Test func hiddenUninstalledJobsAreOmittedAndCounted() {
  let uninstalled = makeJob(
    id: "scrobbler", title: "Scrobbler", label: "local.a", kind: .daemon,
    installed: false, verdict: .notInstalled)
  let state = makeState(jobs: [uninstalled])
  var watch = StateWatch()
  let menu = MenuModel.build(
    MenuInput(
      state: watch.read(.loaded(state), at: 0), disabledLabels: [:], now: baseNow,
      calendar: utcCalendar, version: "0.1.0", refreshing: false, refreshFailed: false,
      canRunCommands: true, hiddenUninstalled: ["scrobbler"]))
  #expect(menu.jobs.isEmpty)
  #expect(menu.hiddenCount == 1)
}
