import Foundation
import MenubarKitCore
import ToolboxCore

// What the tests of a job's problems share: a tray that reads one state file after another.

private let start = Date(timeIntervalSince1970: 1_797_177_600)  // 2026-12-13T16:00:00Z

private var utcCalendar: Calendar {
  var calendar = Calendar(identifier: .gregorian)
  calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
  return calendar
}

func problem(
  _ text: String, _ light: Light = .attention, cause: String? = nil, causes: Set<String> = []
) -> JobProblem {
  JobProblem(text: text, light: light, cause: cause, causes: causes)
}

/// A tray that reads one state file after another and remembers what it acknowledged.
struct Tray {
  private var watch = StateWatch()
  private var minutes = 0.0
  private(set) var acknowledgments = Acknowledgments()
  var disabled: [String: Bool] = [:]
  /// Whether the last refresh failed, so an old file is what there is.
  var refreshFailed = false
  private(set) var menu: ToolboxCore.Menu?

  var row: JobRow? { menu.flatMap { $0.jobs.first } }
  /// The menu bar's number, nil when it shows none.
  var count: String? { menu.flatMap { $0.bar.count } }

  /// Read the file of a refresh five minutes after the last one.
  mutating func read(
    _ verdict: JobVerdict = .attention, _ problems: [JobProblem] = [], summary: String = "line",
    reasons: [String] = [], unchecked: Bool = false, topics: [String] = [],
    slow: Bool = false, answeredMinutesAgo: Double? = 0, fileMinutesAgo: Double = 0
  ) {
    minutes += 5
    let now = start.addingTimeInterval(minutes * 60)
    let job = JobSnapshot(
      id: "scrobbler", title: "Scrobbler", label: "local.a", kind: .daemon, installed: true,
      verdict: verdict, summary: summary, reasons: reasons, lastActivityAt: nil, schedule: nil,
      logPath: nil, slow: slow,
      answeredAt: answeredMinutesAgo.map { now.addingTimeInterval(-$0 * 60) },
      problems: problems, unchecked: unchecked, uncheckedTopics: topics)
    take(
      .loaded(
        ToolboxState(
          format: 1, generatedAt: now.addingTimeInterval(-fileMinutesAgo * 60),
          runner: RunnerSnapshot(installed: true, healthy: true, summary: "", appPath: nil),
          jobs: [job])))
  }

  mutating func take(_ load: StateLoad<ToolboxState>) {
    var input = MenuInput(
      state: watch.read(load, at: minutes * 60), disabledLabels: disabled,
      now: start.addingTimeInterval(minutes * 60), calendar: utcCalendar, version: "1",
      refreshing: false, refreshFailed: refreshFailed, canRunCommands: true,
      acknowledgments: acknowledgments)
    acknowledgments.reconcile(with: input)
    input.acknowledgments = acknowledgments
    menu = MenuModel.build(input)
  }

  mutating func acknowledge() { acknowledgments.acknowledge(row?.active ?? []) }

  /// Quit, and start again from what was kept.
  mutating func restart() {
    acknowledgments = Acknowledgments(stored: acknowledgments.stored)
    watch = StateWatch()
  }
}
