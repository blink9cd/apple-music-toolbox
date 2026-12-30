import Foundation
import MenubarKitCore

/// `state.json` as read, with how each answer in it stands.
public struct StateStanding: Equatable, Sendable {
  /// The file as read.
  public let load: StateLoad<ToolboxState>
  /// How the file itself stands, by the time it was generated: a refresh that keeps failing
  /// or running out of time leaves the same file, which turns overdue.
  public let file: Standing<Date>
  /// How each job's answer stands, by the job's id.
  public let jobs: [String: Standing<JobSnapshot>]
  /// How the Runner's answer stands, or nil when no file is loaded.
  public let runner: Standing<RunnerSnapshot>?

  /// The loaded snapshot, or nil.
  public var snapshot: ToolboxState? {
    if case .loaded(let snapshot) = load { snapshot } else { nil }
  }

  /// Whether nothing new has been collected for the whole limit.
  public var isOverdue: Bool {
    if case .overdue = file { true } else { false }
  }

  /// How `job` stands; a job this standing was not built from is taken as it is.
  public func standing(of job: JobSnapshot) -> Standing<JobSnapshot> {
    jobs[job.id] ?? .current(job)
  }
}

/// Follows `state.json` from read to read and counts how long each probe has been slow.
///
/// The answers live in the file, so a tray that starts again shows a known failure at once.
/// The hour lives here, in time awake (`MenubarClock.now`), and starts again with the tray:
/// a night asleep, or with the tray closed, is not slowness.
public struct StateWatch: Equatable, Sendable {
  /// When the last file seen was generated.
  private var seen: Date?
  private var file = Patience<Date>()
  private var jobs: [String: ProbeWatch<JobSnapshot>] = [:]
  private var runner = ProbeWatch<RunnerSnapshot>()

  /// A watch that has seen no file.
  public init() {}

  /// Take one read of the file at `now`, on the tray's awake clock.
  public mutating func read(_ load: StateLoad<ToolboxState>, at now: Double) -> StateStanding {
    guard case .loaded(let state) = load else {
      return StateStanding(load: load, file: file.slow(at: now), jobs: [:], runner: nil)
    }
    let isNew = state.generatedAt != seen
    seen = state.generatedAt
    var standings: [String: Standing<JobSnapshot>] = [:]
    var activeIDs: Set<String> = []
    for job in state.jobs {
      activeIDs.insert(job.id)
      standings[job.id] = jobs[job.id, default: ProbeWatch()].take(job, isNew: isNew, at: now)
    }
    jobs = jobs.filter { activeIDs.contains($0.key) }
    return StateStanding(
      load: load,
      file: isNew ? file.answered(state.generatedAt, at: now) : file.slow(at: now),
      jobs: standings,
      runner: runner.take(state.runner, isNew: isNew, at: now))
  }
}

/// One probe's patience, fed from its entries in the state file.
private struct ProbeWatch<Value: ProbeAnswer>: Equatable, Sendable {
  private var patience = Patience<Value>()
  /// The answer that `patience` holds, or nil before the first.
  private var held: Value?

  /// Take the probe's entry at `now`. `isNew` is false when the same file is read again,
  /// which is no new answer and so starts no count again.
  mutating func take(_ entry: Value, isNew: Bool, at now: Double) -> Standing<Value> {
    guard entry.installed else {
      // An app that is gone leaves nothing to hold once it is installed again.
      self = ProbeWatch()
      return .current(entry)
    }
    if !entry.slow {
      if isNew { answer(entry, at: now) }
      return .current(entry)
    }
    if keepsNewerAnswer(entry) { answer(entry, at: now) }
    return patience.slow(at: now)
  }

  /// Whether a slow `entry` keeps an answer this watch has not seen: any, for a tray that has
  /// just started, or a later one than it holds, given in a file it never read.
  private func keepsNewerAnswer(_ entry: Value) -> Bool {
    guard let given = entry.answeredAt else { return false }
    guard let known = held?.answeredAt else { return true }
    return given > known
  }

  private mutating func answer(_ entry: Value, at now: Double) {
    _ = patience.answered(entry, at: now)
    held = entry
  }
}
