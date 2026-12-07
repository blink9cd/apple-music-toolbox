import Foundation
import Testing

@testable import ScrobblerCore

// The coordinator's fakes. The transport fake is `FakeTransport`, beside the drainer's own
// test rig, so one type of that name serves both suites.

/// A Music bridge answering from settable results and logging every call.
@MainActor
final class FakeMusicBridge: MusicBridge {
  /// Whether Music is running.
  var running = true
  /// What the next position read returns.
  var position: Result<PositionRead, SnapshotReadError> = .failure(.musicNotRunning)
  /// What the next snapshot read returns.
  var snapshot: Result<TrackSnapshot, SnapshotReadError> = .failure(.noCurrentTrack)
  /// The answer each permission request gets at once; nil holds the request, as the user
  /// does by not yet answering the prompt, until `answerPermission` gives one.
  var permission: AutomationPermission? = .granted
  /// The permission requests being held, oldest first, each made while `permission` was
  /// nil. More than one waits when the coordinator gave up on a request and asked anew.
  private var heldPermissions: [@MainActor @Sendable (AutomationPermission) -> Void] = []
  /// Each call, by name, in order.
  private(set) var calls: [String] = []
  /// Called with each call's name as the call begins, so a test can look at what the
  /// coordinator had already done by then.
  var observe: (@MainActor (String) -> Void)?
  /// The notice handler `start` was given.
  private var onNotice: (@MainActor (PlayerNotice) -> Void)?
  /// The quit handler `start` was given.
  private var onQuit: (@MainActor () -> Void)?

  func start(
    onNotice: @escaping @MainActor (PlayerNotice) -> Void, onQuit: @escaping @MainActor () -> Void
  ) {
    note("start")
    self.onNotice = onNotice
    self.onQuit = onQuit
  }

  func isMusicRunning() -> Bool {
    note("running")
    return running
  }

  func requestPermission(_ done: @escaping @MainActor @Sendable (AutomationPermission) -> Void) {
    note("permission")
    if let permission { done(permission) } else { heldPermissions.append(done) }
  }

  /// Answer the oldest held permission request with `answer`, as the user clicking the
  /// prompt, or as a request the system kept for long finally returning. Answering with none held
  /// is the test's failure, recorded rather than trapped so the rest of the run reports.
  func answerPermission(_ answer: AutomationPermission) {
    guard !heldPermissions.isEmpty else {
      Issue.record("no permission request is held to answer")
      return
    }
    heldPermissions.removeFirst()(answer)
  }

  func readPosition() -> Result<PositionRead, SnapshotReadError> {
    note("position")
    return position
  }

  func readSnapshot() -> Result<TrackSnapshot, SnapshotReadError> {
    note("snapshot")
    return snapshot
  }

  /// Post `notice` as Music would.
  func post(_ notice: PlayerNotice) {
    onNotice?(notice)
  }

  /// Quit Music.
  func quit() {
    running = false
    onQuit?()
  }

  /// Record the call `name` and show it to `observe`.
  private func note(_ name: String) {
    calls.append(name)
    observe?(name)
  }

  /// How many times `name` was called.
  func count(_ name: String) -> Int {
    calls.filter { $0 == name }.count
  }
}

/// A scheduler on a manual clock: `advance(by:)` fires each due task in time order.
@MainActor
final class FakeScheduler: Scheduler {
  /// One scheduled task.
  final class Job: Cancellable {
    var due: Double
    let every: Double?
    let body: @MainActor () -> Void
    var canceled = false

    init(due: Double, every: Double?, body: @escaping @MainActor () -> Void) {
      self.due = due
      self.every = every
      self.body = body
    }

    func cancel() {
      canceled = true
    }
  }

  /// The manual clock, in Unix seconds.
  var now: Double
  /// Every task scheduled and not yet finished.
  private(set) var jobs: [Job] = []

  init(now: Double) {
    self.now = now
  }

  func repeating(every: Double, _ body: @escaping @MainActor () -> Void) -> any Cancellable {
    add(Job(due: now + every, every: every, body: body))
  }

  func once(after: Double, _ body: @escaping @MainActor () -> Void) -> any Cancellable {
    add(Job(due: now + after, every: nil, body: body))
  }

  /// Move the clock on by `seconds`, firing each task as its time comes.
  func advance(by seconds: Double) {
    let end = now + seconds
    while let job = nextDue(by: end) {
      now = job.due
      if let every = job.every { job.due += every } else { job.canceled = true }
      job.body()
    }
    now = end
  }

  /// The live tasks repeating every `seconds`.
  func repeatingJobs(every seconds: Double) -> [Job] {
    jobs.filter { !$0.canceled && $0.every == seconds }
  }

  /// The one-shot tasks still waiting to run.
  func pendingOnceJobs() -> [Job] {
    jobs.filter { !$0.canceled && $0.every == nil }
  }

  private func add(_ job: Job) -> Job {
    jobs.append(job)
    return job
  }

  /// The earliest live task due by `end`, the first scheduled winning a tie.
  private func nextDue(by end: Double) -> Job? {
    jobs.removeAll(where: \.canceled)
    return jobs.filter { $0.due <= end }.min { $0.due < $1.due }
  }
}

/// A now-playing sink that keeps every record it is given.
@MainActor
final class RecordingSink: NowPlayingSink {
  private(set) var records: [NowPlayingRecord] = []

  func publish(_ record: NowPlayingRecord) {
    records.append(record)
  }
}
