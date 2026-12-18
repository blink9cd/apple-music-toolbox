import Foundation
import MenubarKitCore

/// Commands the menu-bar app invokes, and failure-line extraction from their outcomes.
public enum ToolboxCommands {
  /// Maximum wall-clock seconds for `menubar.py --mode refresh` (4 sequential 15 s probes plus overhead).
  public static let refreshTimeoutSeconds: Double = 70
  /// Maximum wall-clock seconds for `menubar.py --mode switch`.
  public static let switchTimeoutSeconds: Double = 30
  /// Maximum wall-clock seconds for `menubar.py --mode kickstart`.
  public static let kickstartTimeoutSeconds: Double = 30
  /// Maximum wall-clock seconds for `menubar.py --mode enable|disable`.
  public static let loginTimeoutSeconds: Double = 30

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
      timeoutSeconds: switchTimeoutSeconds)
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
      timeoutSeconds: loginTimeoutSeconds)
  }

  /// Query launchd's per-user disabled override table: `/bin/launchctl print-disabled gui/<uid>`.
  public static func printDisabled(uid: UInt32) -> Command {
    LaunchdOverrides.command(uid: uid)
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
