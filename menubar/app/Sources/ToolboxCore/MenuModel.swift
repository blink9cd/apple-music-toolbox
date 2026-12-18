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
  /// Optional multi-line tooltip detailing attention or error reasons.
  public let help: String?

  /// Create a job row.
  public init(
    id: String,
    title: String,
    label: String,
    light: Light,
    detail: String,
    time: String?,
    help: String?
  ) {
    self.id = id
    self.title = title
    self.label = label
    self.light = light
    self.detail = detail
    self.time = time
    self.help = help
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
  /// Per-job health rows.
  public let jobs: [JobRow]
  /// Installed jobs in display order (used for Settings switches).
  public let installedJobs: [JobSnapshot]
  /// Installed scheduled jobs (used for Run Now actions).
  public let installedScheduledJobs: [JobSnapshot]
  /// Whether the loaded state snapshot is stale.
  public let isStale: Bool
  /// Optional problem line when `state.json` is unreadable.
  public let stateProblem: String?
}

/// Inputs needed to derive a `Menu` at a point in time.
public struct MenuInput: Equatable, Sendable {
  /// Loaded, missing, or unreadable `state.json`.
  public let state: StateLoad<ToolboxState>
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
  /// Whether settings loaded cleanly so commands can run.
  public let canRunCommands: Bool

  /// Create a `MenuInput`.
  public init(
    state: StateLoad<ToolboxState>,
    disabledLabels: [String: Bool],
    now: Date,
    calendar: Calendar,
    version: String,
    refreshing: Bool,
    canRunCommands: Bool
  ) {
    self.state = state
    self.disabledLabels = disabledLabels
    self.now = now
    self.calendar = calendar
    self.version = version
    self.refreshing = refreshing
    self.canRunCommands = canRunCommands
  }
}

/// Pure derivation of `Menu` from `ToolboxState`, launchd overrides, and the current clock.
public enum MenuModel {
  /// Build the menu model for `input`.
  public static func build(_ input: MenuInput) -> Menu {
    switch input.state {
    case .unreadable(let reason):
      return buildUnavailable(
        input: input, dot: .failed, badge: "State unreadable", stateProblem: reason)
    case .missing:
      return buildUnavailable(
        input: input, dot: .attention, badge: "No state yet", stateProblem: nil)
    case .loaded(let snapshot):
      return buildLoaded(snapshot: snapshot, input: input)
    }
  }

  private static func buildUnavailable(
    input: MenuInput, dot: BarDot, badge: String, stateProblem: String?
  ) -> Menu {
    let shownBadge = input.refreshing ? "Refreshing…" : badge
    return Menu(
      title: ToolboxSettings.displayName,
      version: input.version,
      bar: BarState(count: nil, dot: dot),
      barSpoken: "\(ToolboxSettings.displayName): \(shownBadge)",
      badge: shownBadge,
      jobs: [],
      installedJobs: [],
      installedScheduledJobs: [],
      isStale: false,
      stateProblem: stateProblem)
  }

  private static func buildLoaded(snapshot: ToolboxState, input: MenuInput) -> Menu {
    let tally = tallyJobs(snapshot.jobs, input: input)
    let isStale = snapshot.isStale(now: input.now)
    let problemCount = tally.errorCount + tally.attentionCount
    let worst = worstLight(errorCount: tally.errorCount, attentionCount: tally.attentionCount)
    let dot: BarDot? =
      if tally.errorCount > 0 {
        .failed
      } else if tally.attentionCount > 0 || isStale {
        .attention
      } else {
        nil
      }
    let countText = BarState(problems: problemCount, worst: worst).count
    let baseBadge = aggregateBadge(
      problemCount: problemCount, isStale: isStale, installedCount: tally.installedJobs.count)
    let badge = input.refreshing ? "Refreshing…" : baseBadge
    return Menu(
      title: ToolboxSettings.displayName,
      version: input.version,
      bar: BarState(count: countText, dot: dot),
      barSpoken: "\(ToolboxSettings.displayName): \(badge)",
      badge: badge,
      jobs: tally.rows,
      installedJobs: tally.installedJobs,
      installedScheduledJobs: tally.installedScheduledJobs,
      isStale: isStale,
      stateProblem: nil)
  }

  private struct JobTally {
    var rows: [JobRow] = []
    var installedJobs: [JobSnapshot] = []
    var installedScheduledJobs: [JobSnapshot] = []
    var errorCount = 0
    var attentionCount = 0
  }

  private static func tallyJobs(_ jobs: [JobSnapshot], input: MenuInput) -> JobTally {
    var tally = JobTally()
    for job in jobs {
      if job.installed && job.verdict != .notInstalled {
        tally.installedJobs.append(job)
        if job.kind == .scheduled { tally.installedScheduledJobs.append(job) }
      }
      let evaluated = evaluateJob(job, input: input)
      tally.rows.append(evaluated.row)
      tally.errorCount += evaluated.errorIncrement
      tally.attentionCount += evaluated.attentionIncrement
    }
    return tally
  }

  private struct EvaluatedJob {
    let row: JobRow
    let errorIncrement: Int
    let attentionIncrement: Int
  }

  private static func evaluateJob(_ job: JobSnapshot, input: MenuInput) -> EvaluatedJob {
    guard job.installed else { return notInstalledResult(job) }
    let isEnabled = LaunchdOverrides.isOn(job.label, in: input.disabledLabels)
    switch job.verdict {
    case .notInstalled:
      return notInstalledResult(job)
    case .healthy:
      return activeResult(job, isEnabled: isEnabled, light: .good, input: input)
    case .attention:
      return activeResult(job, isEnabled: isEnabled, light: .attention, input: input)
    case .error:
      return activeResult(job, isEnabled: isEnabled, light: .failed, input: input)
    }
  }

  private static func notInstalledResult(_ job: JobSnapshot) -> EvaluatedJob {
    EvaluatedJob(
      row: JobRow(
        id: job.id, title: job.title, label: job.label, light: .unknown,
        detail: "Not installed", time: nil, help: nil),
      errorIncrement: 0,
      attentionIncrement: 0)
  }

  private static func activeResult(
    _ job: JobSnapshot, isEnabled: Bool, light: Light, input: MenuInput
  ) -> EvaluatedJob {
    guard isEnabled else {
      return EvaluatedJob(
        row: JobRow(
          id: job.id, title: job.title, label: job.label, light: .off,
          detail: "Off", time: nil, help: nil),
        errorIncrement: 0,
        attentionIncrement: 0)
    }
    let timeText = job.lastActivityAt.map {
      StatusTime.text($0, now: input.now, calendar: input.calendar)
    }
    let helpText = job.reasons.isEmpty ? nil : job.reasons.joined(separator: "\n")
    return EvaluatedJob(
      row: JobRow(
        id: job.id, title: job.title, label: job.label, light: light,
        detail: job.summary, time: timeText, help: helpText),
      errorIncrement: light == .failed ? 1 : 0,
      attentionIncrement: light == .attention ? 1 : 0)
  }

  private static func worstLight(errorCount: Int, attentionCount: Int) -> Light? {
    if errorCount > 0 { return .failed }
    if attentionCount > 0 { return .attention }
    return nil
  }

  private static func aggregateBadge(
    problemCount: Int, isStale: Bool, installedCount: Int
  ) -> String {
    if problemCount > 0 {
      let noun = problemCount == 1 ? "issue" : "issues"
      return "\(problemCount) \(noun)"
    }
    if isStale { return "Stale" }
    if installedCount == 0 { return "No jobs installed" }
    return "Healthy"
  }
}
