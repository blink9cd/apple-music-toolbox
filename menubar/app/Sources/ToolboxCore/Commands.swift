import Foundation
import MenubarKitCore

/// Commands the menu-bar app invokes, and failure-line extraction from their outcomes.
public enum ToolboxCommands {
  /// Maximum wall-clock seconds for `menubar.py --mode refresh`: five probes of at most
  /// 120 s, two at a time, take 360 s, and the rest is for a slow start and the writes. A
  /// refresh stopped here writes nothing, so this must never end one that still works.
  public static let refreshTimeoutSeconds: Double = 420
  /// Maximum wall-clock seconds for `menubar.py --mode kickstart`: one launchctl call of at
  /// most 60 s, and a slow start.
  public static let kickstartTimeoutSeconds: Double = 120
  /// Maximum wall-clock seconds for refused, config, and doctor backend calls, which read
  /// and write small files: all of it is for a slow start.
  public static let interactiveTimeoutSeconds: Double = 120
  /// Maximum wall-clock seconds for interactive workflow executions: a run of at most 600 s,
  /// an import of at most 120 s, and a slow start.
  public static let workflowTimeoutSeconds: Double = 780
  /// Maximum wall-clock seconds for interactive install/reinstall/uninstall calls: a run of
  /// at most 300 s and a slow start.
  public static let lifecycleTimeoutSeconds: Double = 360
  /// The exit code of a command that only ran out of time, or found a refresh running.
  static let tryAgainExit: Int32 = 75

  /// Collect fresh state and render `status.html`: `python menubar.py --mode refresh`.
  public static func refresh(_ settings: ToolboxSettings) -> Command {
    Command(
      executable: settings.python,
      arguments: [settings.menubarScript, "--mode", "refresh"],
      timeoutSeconds: refreshTimeoutSeconds)
  }

  /// Switch a job's LaunchAgent on or off:
  /// `python menubar.py --mode switch --agent <label> --state on|off`.
  public static func switchAgent(
    _ settings: ToolboxSettings, label: String, on turnOn: Bool
  ) -> Command {
    Command(
      executable: settings.python,
      arguments: [
        settings.menubarScript, "--mode", "switch", "--agent", label,
        "--state", turnOn ? "on" : "off",
      ],
      timeoutSeconds: agentSwitchLimitSeconds)
  }

  /// Run an installed scheduled job immediately:
  /// `python menubar.py --mode kickstart --agent <label>`.
  public static func kickstart(_ settings: ToolboxSettings, label: String) -> Command {
    Command(
      executable: settings.python,
      arguments: [settings.menubarScript, "--mode", "kickstart", "--agent", label],
      timeoutSeconds: kickstartTimeoutSeconds)
  }

  /// Switch Start at login on or off: `python menubar.py --mode enable|disable`.
  public static func loginToggle(_ settings: ToolboxSettings, on turnOn: Bool) -> Command {
    LoginToggle.command(
      python: settings.python,
      menubar: settings.menubarScript,
      turnOn: turnOn,
      timeoutSeconds: agentSwitchLimitSeconds)
  }

  /// Query launchd's per-user disabled override table: `/bin/launchctl print-disabled gui/<uid>`.
  public static func printDisabled(uid: UInt32) -> Command {
    LaunchdOverrides.command(uid: uid)
  }

  /// List refused scrobbler entries: `python menubar.py --mode refused-list`.
  public static func refusedList(_ settings: ToolboxSettings) -> Command {
    Command(
      executable: settings.python,
      arguments: [settings.menubarScript, "--mode", "refused-list"],
      timeoutSeconds: interactiveTimeoutSeconds)
  }

  /// Retry one refused entry (`--entry=`, joined so that a name may start with a dash) or all
  /// (`--all`).
  public static func refusedRetry(_ settings: ToolboxSettings, entry: String?) -> Command {
    let tail = entry.map { ["--entry=\($0)"] } ?? ["--all"]
    return Command(
      executable: settings.python,
      arguments: [settings.menubarScript, "--mode", "refused-retry"] + tail,
      timeoutSeconds: interactiveTimeoutSeconds)
  }

  /// Read one editable job configuration: `python menubar.py --mode config-get --target <t>`.
  public static func configGet(_ settings: ToolboxSettings, target: ConfigTarget) -> Command {
    Command(
      executable: settings.python,
      arguments: [settings.menubarScript, "--mode", "config-get", "--target", target.rawValue],
      timeoutSeconds: interactiveTimeoutSeconds)
  }

  /// Validate and atomically save one job configuration.
  public static func configSet(
    _ settings: ToolboxSettings, target: ConfigTarget, json: String
  ) -> Command {
    Command(
      executable: settings.python,
      arguments: [
        settings.menubarScript, "--mode", "config-set",
        "--target", target.rawValue, "--config-json", json,
      ],
      timeoutSeconds: interactiveTimeoutSeconds)
  }

  /// Run one validated workflow action and return structured JSON output.
  public static func runWorkflow(
    _ settings: ToolboxSettings, workflow: WorkflowKind, argsJSON: String
  ) -> Command {
    Command(
      executable: settings.python,
      arguments: [
        settings.menubarScript, "--mode", "run-workflow",
        "--workflow", workflow.rawValue, "--workflow-args", argsJSON,
      ],
      timeoutSeconds: workflowTimeoutSeconds)
  }

  /// Run read-only preflight doctor checks: `python menubar.py --mode doctor`.
  public static func doctor(_ settings: ToolboxSettings) -> Command {
    Command(
      executable: settings.python,
      arguments: [settings.menubarScript, "--mode", "doctor"],
      timeoutSeconds: interactiveTimeoutSeconds)
  }

  /// Run an allowlisted lifecycle action on one component.
  public static func manageComponent(
    _ settings: ToolboxSettings, component: LifecycleTarget, action: LifecycleAction
  ) -> Command {
    Command(
      executable: settings.python,
      arguments: [
        settings.menubarScript, "--mode", "manage-component",
        "--component", component.rawValue, "--action", action.rawValue,
      ],
      timeoutSeconds: lifecycleTimeoutSeconds)
  }

  /// Repair `settings.json` atomically at mode 0600.
  public static func repairSettings(_ settings: ToolboxSettings) -> Command {
    Command(
      executable: settings.python,
      arguments: [settings.menubarScript, "--mode", "repair-settings"],
      timeoutSeconds: interactiveTimeoutSeconds)
  }

  /// Tighten `~/.config/listensmith/token` permissions to 0600 without reading bytes.
  public static func fixTokenPermissions(_ settings: ToolboxSettings) -> Command {
    Command(
      executable: settings.python,
      arguments: [settings.menubarScript, "--mode", "fix-token-permissions"],
      timeoutSeconds: interactiveTimeoutSeconds)
  }

  /// Shown in place of a failure when `wasSlow`. A refresh stopped at its limit and one
  /// refused because another was running both read it, so it says only what holds for both.
  public static let slowRefreshNote =
    "Nothing new from the last refresh; the tray will try again"
  /// Shown when the status page cannot open yet, for the same two reasons.
  public static let pageNotReadyNote =
    "The status page is not ready yet; try again in a few minutes"

  /// Whether a refresh was only slow: stopped at its limit, or refused because one was
  /// already running. The last state still stands, so this is no failure.
  public static func wasSlow(_ outcome: CommandOutcome) -> Bool {
    switch outcome {
    case .timedOut: true
    case .exited(let code, output: _, errorTail: _): code == tryAgainExit
    case .couldNotStart: false
    }
  }

  /// Failure line for `refresh` or `kickstart`, preferring stderr's last line over stdout.
  public static func commandFailure(for outcome: CommandOutcome) -> String? {
    failure(for: outcome) { errorTail, output in errorTail ?? output }
  }

  /// Failure line for a switch command, preferring stdout's first line over stderr.
  public static func switchFailure(for outcome: CommandOutcome) -> String? {
    failure(for: outcome) { errorTail, output in output ?? errorTail }
  }

  private static func failure(
    for outcome: CommandOutcome, pick: (String?, String?) -> String?
  ) -> String? {
    switch outcome {
    case .exited(let code, let output, let errorTail):
      guard code != 0 else { return nil }
      let text = String(bytes: output, encoding: .utf8) ?? ""
      let first = text.split(whereSeparator: \.isNewline).first.map(String.init)
      return pick(errorTail.isEmpty ? nil : errorTail, first) ?? "exit \(code)"
    case .timedOut:
      return "timed out"
    case .couldNotStart(let reason):
      return "could not start: \(reason)"
    }
  }
}
