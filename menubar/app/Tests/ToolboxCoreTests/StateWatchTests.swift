import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

private let start = Date(timeIntervalSince1970: 1_797_177_600)  // 2026-12-13T16:00:00Z

private var utcCalendar: Calendar {
  var calendar = Calendar(identifier: .gregorian)
  calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
  return calendar
}

private func job(
  _ verdict: JobVerdict, installed: Bool = true, slow: Bool = false, answeredAt: Date? = nil
) -> JobSnapshot {
  JobSnapshot(
    id: "backup_check", title: "Backup Check", label: "local.c", kind: .scheduled,
    installed: installed, verdict: verdict, summary: "line", reasons: [], lastActivityAt: nil,
    schedule: nil, logPath: nil, slow: slow, answeredAt: answeredAt)
}

/// The state file of the refresh `minutes` after `start`.
private func file(minutes: Double, _ job: JobSnapshot) -> StateLoad<ToolboxState> {
  .loaded(
    ToolboxState(
      format: 1, generatedAt: start.addingTimeInterval(minutes * 60),
      runner: RunnerSnapshot(
        installed: job.installed, healthy: job.verdict == .healthy, summary: "runner",
        appPath: nil, slow: job.slow, answeredAt: job.answeredAt),
      jobs: [job]))
}

private func face(_ standing: StateStanding) -> ProbeFace? {
  standing.jobs["backup_check"].map { ProbeFace.of($0, now: start, calendar: utcCalendar) }
}

@Test func slowRefreshesHoldTheAnswerThenTurnOverdue() {
  var watch = StateWatch()
  let good = job(.healthy, answeredAt: start)
  let held = job(.healthy, slow: true, answeredAt: start)
  #expect(watch.read(file(minutes: 0, good), at: 0).jobs["backup_check"] == .current(good))
  let half = watch.read(file(minutes: 30, held), at: 1800)
  #expect(half.jobs["backup_check"] == .held(good, ageSeconds: 1800))
  #expect(face(half)?.light == .good)
  let hour = watch.read(file(minutes: 60, held), at: 3600)
  #expect(hour.jobs["backup_check"] == .overdue(good, ageSeconds: 3600))
  #expect(face(hour)?.light == .attention)
  #expect(face(hour)?.detail == "No answer since 4:00 PM: line")
  #expect(!hour.isOverdue)
  // The Runner's own probe is followed alike.
  if case .overdue(.some, ageSeconds: 3600) = hour.runner {
  } else {
    Issue.record("the runner must be overdue, not \(String(describing: hour.runner))")
  }
}

@Test func aTrayThatStartsAgainShowsAKnownFailure() {
  var watch = StateWatch()
  let kept = job(.error, slow: true, answeredAt: start)
  let standing = watch.read(file(minutes: 90, kept), at: 50)
  #expect(standing.jobs["backup_check"] == .held(kept, ageSeconds: 0))
  #expect(face(standing)?.light == .failed)
  // Growing old does not ease a failure into an orange one.
  let old = watch.read(file(minutes: 150, kept), at: 3650)
  #expect(face(old)?.light == .failed)
}

@Test func aNewerAnswerInAFileNeverReadIsTaken() {
  var watch = StateWatch()
  let later = start.addingTimeInterval(300)
  _ = watch.read(file(minutes: 0, job(.healthy, answeredAt: start)), at: 0)
  // The refresh at 5 minutes failed the job; the tray only reads the slow one after it.
  let failed = job(.error, slow: true, answeredAt: later)
  let next = watch.read(file(minutes: 10, failed), at: 600)
  #expect(next.jobs["backup_check"] == .held(failed, ageSeconds: 0))
  #expect(face(next)?.light == .failed)
  let runner = next.runner.map { ProbeFace.of($0, now: start, calendar: utcCalendar) }
  #expect(runner?.light == .attention)
  // The same answer read again is no newer one, so its hour goes on.
  let hour = watch.read(file(minutes: 70, failed), at: 4200)
  #expect(hour.jobs["backup_check"] == .overdue(failed, ageSeconds: 3600))
}

@Test func readingOneFileAgainIsNoNewAnswer() {
  var watch = StateWatch()
  let good = job(.healthy, answeredAt: start)
  let same = file(minutes: 0, good)
  _ = watch.read(same, at: 0)
  #expect(watch.read(same, at: 3500).jobs["backup_check"] == .current(good))
  #expect(watch.read(same, at: 3600).isOverdue)
  let slow = file(minutes: 61, job(.healthy, slow: true, answeredAt: start))
  let next = watch.read(slow, at: 3660)
  #expect(!next.isOverdue)
  #expect(face(next)?.light == .attention)
}

@Test func aJobThatWasGoneHasNoAnswerToHold() {
  var watch = StateWatch()
  _ = watch.read(file(minutes: 0, job(.error, answeredAt: start)), at: 0)
  _ = watch.read(file(minutes: 5, job(.notInstalled, installed: false)), at: 300)
  let back = watch.read(file(minutes: 10, job(.notInstalled, slow: true)), at: 600)
  #expect(back.jobs["backup_check"] == .waiting)
  #expect(face(back)?.word == "Waiting")
  let never = watch.read(file(minutes: 70, job(.notInstalled, slow: true)), at: 4200)
  #expect(face(never)?.light == .attention)
  #expect(face(never)?.detail == "No answer for over an hour")
}

@Test func everyVerdictAndRunnerHasItsWord() {
  let words = [JobVerdict.healthy, .attention, .error, .notInstalled].map { job($0).word }
  #expect(words == ["Healthy", "Attention", "Error", "Not installed"])
  #expect(job(.notInstalled).light == .unknown)
  let runners = [true, false].map {
    RunnerSnapshot(installed: true, healthy: $0, summary: "", appPath: nil)
  }
  #expect(runners.map(\.word) == ["Healthy", "Attention"])
  #expect(runners.map(\.light) == [.good, .attention])
  #expect(runners[0].reasons.isEmpty)
}

@Test func aStandingAnswersForAJobItWasNotBuiltFrom() {
  var watch = StateWatch()
  let empty = watch.read(.missing, at: 0)
  let stray = job(.healthy)
  #expect(empty.standing(of: stray) == .current(stray))
  #expect(empty.snapshot == nil)
  #expect(empty.runner == nil)
  let undated = ProbeFace.of(
    Standing.held(stray, ageSeconds: 1), now: start, calendar: utcCalendar)
  #expect(undated.detail == "As of an earlier check: line")
}
