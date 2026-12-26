import Foundation
import MenubarKitCore

/// Setting refused plays aside, and putting them back: the answer, and its words.
public struct RefusedMove: Decodable, Equatable, Sendable {
  /// The plays moved, by file name.
  public let moved: [String]
  /// The plays that could not be, each with why.
  public let failed: [RefusedRetryFailure]

  /// Read when a move ran out of time, which may have moved some of the plays.
  public static let slowNote = "Ran out of time; the list shows what is left, so try again"

  /// Read after a move. The scrobbler counts its folder at its next heartbeat, so the row in
  /// the menu follows a little later.
  public static func note(moved count: Int, back: Bool) -> String {
    guard count > 0 else { return "No refused play to move." }
    let done = back ? "Put \(plays(count)) back." : "Set \(plays(count)) aside."
    return done + " The scrobbler's count follows within a minute."
  }

  /// How many plays are set aside, beside Put Back.
  public static func count(_ count: Int) -> String {
    "\(plays(count)) set aside, kept but not counted"
  }

  private static func plays(_ count: Int) -> String { count == 1 ? "1 play" : "\(count) plays" }
}

extension ToolboxCommands {
  /// Set one refused play aside, or every one when `entry` is nil:
  /// `python menubar.py --mode refused-set-aside`.
  public static func setAside(_ settings: ToolboxSettings, entry: String?) -> Command {
    refusedMove(settings, mode: "refused-set-aside", entry: entry)
  }

  /// Put one play that was set aside back, or every one when `entry` is nil:
  /// `python menubar.py --mode refused-put-back`.
  public static func putBack(_ settings: ToolboxSettings, entry: String? = nil) -> Command {
    refusedMove(settings, mode: "refused-put-back", entry: entry)
  }

  private static func refusedMove(
    _ settings: ToolboxSettings, mode: String, entry: String?
  ) -> Command {
    Command(
      executable: settings.python,
      arguments: [settings.menubarScript, "--mode", mode]
        + (entry.map { ["--entry=\($0)"] } ?? ["--all"]),
      timeoutSeconds: interactiveTimeoutSeconds)
  }
}
