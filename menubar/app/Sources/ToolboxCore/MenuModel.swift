import Foundation
import MenubarKitCore

/// One job row shown in the menu's JOBS section.
public struct JobRow: Equatable, Sendable {
  /// Stable job identifier.
  public let id: String
  /// Display title.
  public let title: String
  /// LaunchAgent label.
  public let label: String
  /// Health light for the row.
  public let light: Light
  /// One-line status summary.
  public let detail: String
  /// Formatted relative activity timestamp, if applicable.
  public let time: String?
  /// Optional multi-line tooltip: the attention or error reasons, then a slow job's note.
  public let help: String?
  /// The problems that still need a look.
  public let active: [Problem]
  /// The problems that were acknowledged.
  public let acknowledged: [Problem]

  /// Whether every problem of the row was acknowledged, so it is drawn quiet, in place.
  public var isQuiet: Bool { active.isEmpty && !acknowledged.isEmpty }

  /// The one problem the row counts as: its worst that still needs a look, else one that was
  /// acknowledged, else none.
  var problem: Problem? {
    active.min { $0.light.rank < $1.light.rank } ?? acknowledged.first
  }

  /// Create a job row.
  public init(
    id: String,
    title: String,
    label: String,
    light: Light,
    detail: String,
    time: String?,
    help: String?,
    active: [Problem] = [],
    acknowledged: [Problem] = []
  ) {
    self.id = id
    self.title = title
    self.label = label
    self.light = light
    self.detail = detail
    self.time = time
    self.help = help
    self.active = active
    self.acknowledged = acknowledged
  }
}

/// Everything the menu and menu-bar label draw for a point in time.
public struct Menu: Equatable, Sendable {
  /// Title row heading.
  public let title: String
  /// Title row version string.
  public let version: String
  /// Quiet menu-bar indicator state.
  public let bar: BarState
  /// VoiceOver description for the menu-bar item.
  public let barSpoken: String
  /// Short aggregate status badge text.
  public let badge: String
  /// Per-job health rows (excluding user-hidden `not_installed` rows).
  public let jobs: [JobRow]
  /// Optional Runner health row shown in menu and Overview.
  public let runner: JobRow?
  /// Count of `not_installed` rows currently hidden by the user.
  public let hiddenCount: Int
  /// How many jobs and runner rows Acknowledge all takes.
  public let acknowledgeable: Int
  /// Installed jobs in display order (used for Settings switches).
  public let installedJobs: [JobSnapshot]
  /// Installed scheduled jobs (used for Run Now actions).
  public let installedScheduledJobs: [JobSnapshot]
  /// Whether the loaded state snapshot is stale.
  public let isStale: Bool
  /// Optional problem line when `state.json` is unreadable.
  public let stateProblem: String?

  /// Whether to offer Acknowledge all: only where it saves a click.
  public var offersAcknowledgeAll: Bool { acknowledgeable > 1 }
}

/// Inputs needed to derive a `Menu` at a point in time.
public struct MenuInput: Equatable, Sendable {
  /// `state.json` as read, with how each answer in it stands.
  public let state: StateStanding
  /// Launchd disabled override map (`label -> isDisabled`).
  public let disabledLabels: [String: Bool]
  /// Current wall-clock instant.
  public let now: Date
  /// Calendar used for formatting local clock strings.
  public let calendar: Calendar
  /// App version string shown in the title row.
  public let version: String
  /// Whether a manual refresh is currently running.
  public let refreshing: Bool
  /// Whether the last refresh failed, rather than only being slow.
  public let refreshFailed: Bool
  /// Whether settings loaded cleanly so commands can run.
  public let canRunCommands: Bool
  /// What the user has acknowledged.
  public var acknowledgments: Acknowledgments
  /// `not_installed` job/runner IDs hidden by the user.
  public var hiddenUninstalled: Set<String>

  /// Create a `MenuInput`.
  public init(
    state: StateStanding,
    disabledLabels: [String: Bool],
    now: Date,
    calendar: Calendar,
    version: String,
    refreshing: Bool,
    refreshFailed: Bool,
    canRunCommands: Bool,
    acknowledgments: Acknowledgments = Acknowledgments(),
    hiddenUninstalled: Set<String> = []
  ) {
    self.state = state
    self.disabledLabels = disabledLabels
    self.now = now
    self.calendar = calendar
    self.version = version
    self.refreshing = refreshing
    self.refreshFailed = refreshFailed
    self.canRunCommands = canRunCommands
    self.acknowledgments = acknowledgments
    self.hiddenUninstalled = hiddenUninstalled
  }
}

/// Pure derivation of `Menu` from `ToolboxState`, launchd overrides, and the current clock.
public enum MenuModel {
  /// Build the menu model for `input`.
  public static func build(_ input: MenuInput) -> Menu {
    switch input.state.load {
    case .unreadable(let reason):
      return buildUnavailable(
        input: input, dot: .failed, badge: "State unreadable", stateProblem: reason)
    case .missing:
      // A first refresh may take minutes on a busy machine, so its absence is no problem
      // until it is overdue, or until nothing is going to write it.
      let isProblem = input.state.isOverdue || !isCollecting(input)
      return buildUnavailable(
        input: input, dot: isProblem ? .attention : nil,
        badge: isProblem ? "No state yet" : "Waiting for the first status", stateProblem: nil)
    case .loaded(let snapshot):
      return buildLoaded(snapshot: snapshot, input: input)
    }
  }

  /// Whether a refresh can be expected to bring a newer state.
  private static func isCollecting(_ input: MenuInput) -> Bool {
    input.canRunCommands && !input.refreshFailed
  }

  /// Whether the loaded state is too old to trust: overdue in time awake, or, when no
  /// refresh is going to replace it, by the clock.
  static func isStale(_ snapshot: ToolboxState, input: MenuInput) -> Bool {
    input.state.isOverdue || (!isCollecting(input) && snapshot.isStale(now: input.now))
  }

  private static func buildUnavailable(
    input: MenuInput, dot: BarDot?, badge: String, stateProblem: String?
  ) -> Menu {
    let shownBadge = input.refreshing ? "Refreshing…" : badge
    return Menu(
      title: ToolboxSettings.displayName,
      version: input.version,
      bar: BarState(count: nil, dot: dot),
      barSpoken: "\(ToolboxSettings.displayName): \(shownBadge)",
      badge: shownBadge,
      jobs: [],
      runner: nil,
      hiddenCount: 0,
      acknowledgeable: 0,
      installedJobs: [],
      installedScheduledJobs: [],
      isStale: false,
      stateProblem: stateProblem)
  }

  private static func buildLoaded(snapshot: ToolboxState, input: MenuInput) -> Menu {
    let tally = tallyJobs(snapshot.jobs, input: input)
    let runnerRow = input.state.runner.map { buildRunnerRow($0, input: input) }
    let isStale = isStale(snapshot, input: input)
    var allRows = tally.rows
    if let runnerRow { allRows.append(runnerRow) }
    // A stale state is orange but is not one more job to look at, so it is never counted.
    let split = ProblemSplit(allRows, acknowledgments: input.acknowledgments) { $0.problem }
    let worst = Light.worst([split.worst, isStale ? .attention : nil].compactMap { $0 })
    let baseBadge = aggregateBadge(tally, split: split, isStale: isStale)
    let badge = input.refreshing ? "Refreshing…" : baseBadge
    return Menu(
      title: ToolboxSettings.displayName,
      version: input.version,
      bar: BarState(problems: split.count, worst: worst),
      barSpoken: "\(ToolboxSettings.displayName): \(badge)",
      badge: badge,
      jobs: tally.rows,
      runner: runnerRow,
      hiddenCount: tally.hiddenCount,
      acknowledgeable: split.count,
      installedJobs: tally.installedJobs,
      installedScheduledJobs: tally.installedScheduledJobs,
      isStale: isStale,
      stateProblem: nil)
  }

  private static func buildRunnerRow(
    _ runnerStanding: Standing<RunnerSnapshot>, input: MenuInput
  ) -> JobRow {
    let face = ProbeFace.of(runnerStanding, now: input.now, calendar: input.calendar)
    let all = runnerStanding.namedRunner()
    let looked = all.filter { !input.acknowledgments.suppresses($0.problem) }
    let known = all.filter { input.acknowledgments.suppresses($0.problem) }
    let active = looked.map(\.problem)
    let acknowledged = known.map(\.problem)
    let shown = looked.isEmpty ? known : looked
    let detail: String
    if let first = shown.first {
      let isLate = runnerStanding.isOverdue && first.problem == all.first?.problem
      let whole = isLate && all.count == 1
      let text =
        whole ? face.detail : RowWords.first(first.text, isLate: isLate, lead: face.lead)
      detail = RowWords.counted(text, more: shown.count - 1)
    } else {
      detail = face.detail
    }
    let helpLines = shown.map(\.text) + [face.slowNote].compactMap { $0 }
    let light = Light.worst(active.map(\.light)) ?? face.light
    let row = JobRow(
      id: RunnerSnapshot.rowID,
      title: "Signed Runner",
      label: "local.apple-music-toolbox.runner",
      light: light,
      detail: detail,
      time: nil,
      help: helpLines.isEmpty ? nil : helpLines.joined(separator: "\n"),
      active: active,
      acknowledged: acknowledged)
    return row
  }

  private struct JobTally {
    var rows: [JobRow] = []
    var installedJobs: [JobSnapshot] = []
    var installedScheduledJobs: [JobSnapshot] = []
    var hiddenCount = 0
    var isWaiting: Bool { rows.contains { $0.light == .waiting } }
  }

  private static func tallyJobs(_ jobs: [JobSnapshot], input: MenuInput) -> JobTally {
    var tally = JobTally()
    for job in jobs {
      guard job.isPresent else {
        if input.hiddenUninstalled.contains(job.id) {
          tally.hiddenCount += 1
        } else {
          tally.rows.append(quietRow(job, light: .unknown, detail: "Not installed"))
        }
        continue
      }
      tally.installedJobs.append(job)
      if job.kind == .scheduled { tally.installedScheduledJobs.append(job) }
      guard LaunchdOverrides.isOn(job.label, in: input.disabledLabels) else {
        tally.rows.append(quietRow(job, light: .off, detail: "Off"))
        continue
      }
      tally.rows.append(activeRow(job, input: input))
    }
    return tally
  }

  /// A row for a job with nothing to report.
  private static func quietRow(_ job: JobSnapshot, light: Light, detail: String) -> JobRow {
    JobRow(
      id: job.id, title: job.title, label: job.label, light: light, detail: detail, time: nil,
      help: nil)
  }

  /// A row for a job that is switched on, worded by how its answer stands.
  private static func activeRow(_ job: JobSnapshot, input: MenuInput) -> JobRow {
    let standing = input.state.standing(of: job)
    let face = ProbeFace.of(standing, now: input.now, calendar: input.calendar)
    let words = RowWords(
      job: job.id, standing: standing, face: face, acknowledgments: input.acknowledgments)
    return JobRow(
      id: job.id, title: job.title, label: job.label,
      light: Light.worst(words.active.map(\.light)) ?? face.light, detail: words.detail,
      time: job.lastActivityAt.map {
        StatusTime.text($0, now: input.now, calendar: input.calendar)
      },
      help: words.help, active: words.active, acknowledged: words.acknowledged)
  }

  private static func aggregateBadge(
    _ tally: JobTally, split: ProblemSplit<JobRow>, isStale: Bool
  ) -> String {
    if split.count > 0 { return "\(split.count) \(split.count == 1 ? "issue" : "issues")" }
    if isStale { return "Stale" }
    if tally.installedJobs.isEmpty { return "No jobs installed" }
    if !split.acknowledged.isEmpty { return MenuWords.acknowledged(split.acknowledged.count) }
    if tally.isWaiting { return "Waiting for an answer" }
    return "Healthy"
  }
}
