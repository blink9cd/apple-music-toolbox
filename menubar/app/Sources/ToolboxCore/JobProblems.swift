import Foundation
import MenubarKitCore

/// One thing wrong with a job.
public struct JobProblem: Equatable, Sendable {
  /// The tool's words for it, which may hold an age.
  public let text: String
  /// How bad it is: orange or red.
  public let light: Light
  /// What names its failure, from the collector: the same while the failure lasts, and
  /// another for the next one. Nil when `text` is all there is to go by.
  public let cause: String?
  /// What names each failure it counts, where the tool lists them: a file, a folder, or a
  /// refused play. Its words and its `cause` only count them.
  public let causes: Set<String>

  /// Create a problem.
  public init(text: String, light: Light, cause: String?, causes: Set<String> = []) {
    self.text = text
    self.light = light
    self.cause = cause
    self.causes = causes
  }

  /// This problem as an acknowledgment of `job` remembers it. Each problem has a name of its
  /// own, its cause, so a second one coming or going leaves the first one's acknowledgment. One
  /// that counts failures is named by its topic alone, and has each of them as a cause: one
  /// that goes leaves it quiet, and one that comes shows it. `isWhole` says of a topic whether
  /// this answer looked at all of it; if not, a failure it leaves out may still be there.
  func problem(of job: String, isWhole: (String) -> Bool) -> Problem {
    if !causes.isEmpty, let topic = cause.flatMap(Self.topic) {
      return Problem(
        id: Self.idPrefix(job, topic: topic), causes: causes, light: light,
        remembersCauses: !isWhole(topic))
    }
    let steady = cause ?? Cause.steady(text)
    let known = steady.isEmpty ? text : steady
    return Problem(id: Self.idPrefix(job) + known, cause: known, light: light)
  }

  /// What the id of every problem of `job` starts with.
  static func idPrefix(_ job: String) -> String { "\(job): " }

  /// What the id of every problem of `job` about `topic` starts with.
  static func idPrefix(_ job: String, topic: String) -> String {
    "\(idPrefix(job))\(topic)\(topicEnd)"
  }

  /// What ends the topic, the first word or words of a cause.
  private static let topicEnd = ": "

  /// The topic `cause` starts with, nil when it has none.
  private static func topic(_ cause: String) -> String? {
    cause.range(of: topicEnd).map { String(cause[..<$0.lowerBound]) }
  }
}

extension JobSnapshot {
  /// What is wrong in this answer: the collector's problems, or, in a file from a collector
  /// that wrote none and for a tool that names none, its reasons, or its one line.
  var answeredProblems: [JobProblem] {
    guard [.attention, .error].contains(verdict) else { return [] }
    if !problems.isEmpty { return problems }
    return (reasons.isEmpty ? [summary] : reasons).map {
      JobProblem(text: $0, light: light, cause: nil)
    }
  }
}

extension Standing {
  /// Whether the probe has not answered for the whole limit.
  var isOverdue: Bool {
    if case .overdue = self { true } else { false }
  }
}

extension Standing where Value == JobSnapshot {
  /// What is wrong with the job now. No answer for the whole limit is a problem of its own,
  /// named by the last answer's time, beside those of that answer.
  var problems: [JobProblem] {
    switch self {
    case .current(let job), .held(let job, ageSeconds: _): return job.answeredProblems
    case .waiting: return []
    case .overdue(let job, ageSeconds: _):
      let since = job?.answeredAt.map { "since \($0.ISO8601Format())" } ?? "yet"
      let late = JobProblem(
        text: ProbeFace.neverAnswered, light: .attention, cause: "no answer \(since)")
      return [late] + (job?.answeredProblems ?? [])
    }
  }

  /// Those problems, each as an acknowledgment of `job` remembers it.
  func named(of job: String) -> [(text: String, problem: Problem)] {
    problems.map { ($0.text, $0.problem(of: job, isWhole: isWhole)) }
  }

  /// Whether this is an answer given now that looked at all of `topic`.
  private func isWhole(_ topic: String) -> Bool {
    guard case .current(let job) = self else { return false }
    return !job.unchecked && !job.uncheckedTopics.contains(topic)
  }
}

extension RunnerSnapshot {
  /// Stable job-row id used for Runner acknowledgments and MenuModel rows.
  public static let rowID = "runner"

  /// Problems reported by the Runner when unhealthy or not installed.
  var answeredProblems: [JobProblem] {
    guard !healthy else { return [] }
    if !problems.isEmpty { return problems }
    return (reasons.isEmpty ? [summary] : reasons).map {
      JobProblem(text: $0, light: .attention, cause: nil)
    }
  }
}

extension Standing where Value == RunnerSnapshot {
  /// Problems currently active on the Runner, including overdue waiting state.
  var runnerProblems: [JobProblem] {
    switch self {
    case .current(let runner), .held(let runner, ageSeconds: _): return runner.answeredProblems
    case .waiting: return []
    case .overdue(let runner, ageSeconds: _):
      let since = runner?.answeredAt.map { "since \($0.ISO8601Format())" } ?? "yet"
      let late = JobProblem(
        text: ProbeFace.neverAnswered, light: .attention, cause: "no answer \(since)")
      return [late] + (runner?.answeredProblems ?? [])
    }
  }

  /// Named Runner problems mapped to acknowledgment records.
  func namedRunner() -> [(text: String, problem: Problem)] {
    runnerProblems.map { ($0.text, $0.problem(of: RunnerSnapshot.rowID, isWhole: isWholeRunner)) }
  }

  private func isWholeRunner(_ topic: String) -> Bool {
    guard case .current(let runner) = self else { return false }
    return !runner.unchecked && !runner.uncheckedTopics.contains(topic)
  }
}

extension Acknowledgments {
  /// Drop what no longer holds after a read of the state file.
  ///
  /// Only an answer given now says that a problem is gone, and only when none of its checks
  /// was left out, nor the problem's own topic: the first word of its cause. A slow job, one that is
  /// off or not installed, and a file that is missing, unreadable, or stale say nothing, so
  /// what was acknowledged is kept.
  public mutating func reconcile(with input: MenuInput) {
    guard let snapshot = input.state.snapshot else { return }
    var shown: [Problem] = []
    var recovered: Set<String> = []
    if let runnerStanding = input.state.runner {
      let runnerMine = runnerStanding.namedRunner().map(\.problem)
      shown += runnerMine
      if case .current(let runner) = runnerStanding, !runner.unchecked {
        let prefix = JobProblem.idPrefix(RunnerSnapshot.rowID)
        let unchecked = runner.uncheckedTopics.map {
          JobProblem.idPrefix(RunnerSnapshot.rowID, topic: $0)
        }
        recovered.formUnion(
          stored.keys.filter { id in
            id.hasPrefix(prefix) && !unchecked.contains(where: id.hasPrefix)
              && !runnerMine.contains { $0.id == id }
          })
      }
    }
    for job in snapshot.jobs
    where job.isPresent && LaunchdOverrides.isOn(job.label, in: input.disabledLabels) {
      let standing = input.state.standing(of: job)
      let mine = standing.named(of: job.id).map(\.problem)
      shown += mine
      guard case .current = standing, !job.unchecked else { continue }
      let prefix = JobProblem.idPrefix(job.id)
      let unchecked = job.uncheckedTopics.map { JobProblem.idPrefix(job.id, topic: $0) }
      recovered.formUnion(
        stored.keys.filter { id in
          id.hasPrefix(prefix) && !unchecked.contains(where: id.hasPrefix)
            && !mine.contains { $0.id == id }
        })
    }
    reconcile(
      shown: shown, healthy: recovered,
      readable: !MenuModel.isStale(snapshot, input: input), absent: .unknown)
  }
}
