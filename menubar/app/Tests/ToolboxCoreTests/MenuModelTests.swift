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
  lastActivityAt: Date? = baseNow.addingTimeInterval(-60)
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
    logPath: nil)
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

@Test func allHealthyProducesQuietMenuBar() {
  let state = makeState(jobs: [
    makeJob(id: "scrobbler", title: "Scrobbler", label: "local.a", kind: .daemon),
    makeJob(id: "curation", title: "Curation Export", label: "local.b"),
    makeJob(id: "backup", title: "Backup Check", label: "local.c"),
  ])
  let menu = MenuModel.build(
    MenuInput(
      state: .loaded(state),
      disabledLabels: [:],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: false,
      canRunCommands: true))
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
  let menu = MenuModel.build(
    MenuInput(
      state: .loaded(state),
      disabledLabels: ["local.c": true],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: false,
      canRunCommands: true))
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
  let menu = MenuModel.build(
    MenuInput(
      state: .loaded(state),
      disabledLabels: [:],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: false,
      canRunCommands: true))
  #expect(menu.bar == BarState(count: nil, dot: nil))
  #expect(menu.badge == "No jobs installed")
}

@Test func attentionAndErrorJobsSetDotAndCount() {
  let attentionJob = makeJob(
    id: "curation", title: "Curation Export", label: "local.b",
    verdict: .attention, summary: "Snapshot is old", reasons: ["2 days old"])
  let attentionState = makeState(jobs: [attentionJob])
  let attentionMenu = MenuModel.build(
    MenuInput(
      state: .loaded(attentionState),
      disabledLabels: [:],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: false,
      canRunCommands: true))
  #expect(attentionMenu.bar == BarState(count: "1", dot: .attention))
  #expect(attentionMenu.badge == "1 issue")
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
  let errorMenu = MenuModel.build(
    MenuInput(
      state: .loaded(errorState),
      disabledLabels: [:],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: false,
      canRunCommands: true))
  #expect(errorMenu.bar == BarState(count: "2", dot: .failed))
  #expect(errorMenu.badge == "2 issues")
  #expect(errorMenu.jobs[1].light == .failed)
  #expect(errorMenu.jobs[1].help == "tmutil timed out\nretry needed")
}

@Test func staleAndRefreshingStates() {
  let staleState = makeState(
    generatedAt: baseNow.addingTimeInterval(-600),
    jobs: [makeJob(id: "scrobbler", title: "Scrobbler", label: "local.a", kind: .daemon)])
  let staleMenu = MenuModel.build(
    MenuInput(
      state: .loaded(staleState),
      disabledLabels: [:],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: false,
      canRunCommands: true))
  #expect(staleMenu.bar == BarState(count: nil, dot: .attention))
  #expect(staleMenu.badge == "Stale")
  #expect(staleMenu.isStale)

  let refreshingMenu = MenuModel.build(
    MenuInput(
      state: .loaded(staleState),
      disabledLabels: [:],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: true,
      canRunCommands: true))
  #expect(refreshingMenu.badge == "Refreshing…")
}

@Test func missingAndUnreadableStates() {

  let missingMenu = MenuModel.build(
    MenuInput(
      state: .missing,
      disabledLabels: [:],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: false,
      canRunCommands: true))
  #expect(missingMenu.bar == BarState(count: nil, dot: .attention))
  #expect(missingMenu.badge == "No state yet")
  #expect(missingMenu.jobs.isEmpty)

  let missingRefreshingMenu = MenuModel.build(
    MenuInput(
      state: .missing,
      disabledLabels: [:],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: true,
      canRunCommands: true))
  #expect(missingRefreshingMenu.badge == "Refreshing…")

  let unreadableMenu = MenuModel.build(
    MenuInput(
      state: .unreadable("state file malformed"),
      disabledLabels: [:],
      now: baseNow,
      calendar: utcCalendar,
      version: "0.1.0",
      refreshing: false,
      canRunCommands: true))
  #expect(unreadableMenu.bar == BarState(count: nil, dot: .failed))
  #expect(unreadableMenu.badge == "State unreadable")
  #expect(unreadableMenu.stateProblem == "state file malformed")
}
