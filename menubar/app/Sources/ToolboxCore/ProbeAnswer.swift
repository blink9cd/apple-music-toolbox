import Foundation
import MenubarKitCore

/// One probe's entry in `state.json`: a job's or the Runner's. The entry says whether its
/// probe was slow this time, by a mark the collector writes, and carries the last answer then.
public protocol ProbeAnswer: Equatable, Sendable {
  /// Whether the job or app is installed; what is absent is never slow.
  var installed: Bool { get }
  /// Whether the probe gave no answer this time.
  var slow: Bool { get }
  /// When the answer shown was given, or nil when the probe has never answered.
  var answeredAt: Date? { get }
  /// The light of the answer, with no regard to its age.
  var light: Light { get }
  /// The answer in a word or two, for a badge.
  var word: String { get }
  /// The answer's one line.
  var summary: String { get }
  /// What is wrong, a line each.
  var reasons: [String] { get }
}

/// How one probe reads now: its light, a badge word, a line, and what is wrong.
public struct ProbeFace: Equatable, Sendable {
  /// Read when a probe is slow and has never answered.
  static let waitingDetail = "Slow to answer; no answer yet"
  /// Read when a probe has not answered for the whole limit, nor ever before.
  static let neverAnswered = "No answer for over an hour"

  /// The light beside it.
  public let light: Light
  /// A badge word.
  public let word: String
  /// One line, leading with the answer's time when the answer is not from this refresh.
  public let detail: String
  /// What `detail` leads with then, such as "As of 3:30 PM"; nil for an answer of this refresh
  /// and for a probe that never answered.
  public let lead: String?
  /// What is wrong, a line each.
  public let reasons: [String]
  /// That the probe is slow and when its last answer came, or nil when it answered. It is
  /// no problem, so it is never one of the `reasons` and is never drawn in a color.
  public let slowNote: String?

  /// The face of `standing`, with times worded at `now` in `calendar`'s time zone.
  ///
  /// A held answer keeps its own light. An overdue one is orange, or stays red when the last
  /// answer was a failure, since a failure is not eased by growing old.
  public static func of<Value: ProbeAnswer>(
    _ standing: Standing<Value>, now: Date, calendar: Calendar
  ) -> ProbeFace {
    switch standing {
    case .current(let value):
      return ProbeFace(
        light: value.light, word: value.word, detail: value.summary, lead: nil,
        reasons: value.reasons, slowNote: nil)
    case .held(let value, ageSeconds: _):
      let when = time(of: value, now: now, calendar: calendar)
      let lead = "As of \(when)"
      return ProbeFace(
        light: value.light, word: value.word, detail: "\(lead): \(value.summary)", lead: lead,
        reasons: value.reasons, slowNote: "Slow to answer; last answer \(when)")
    case .waiting:
      return ProbeFace(
        light: .waiting, word: "Waiting", detail: waitingDetail, lead: nil, reasons: [],
        slowNote: nil)
    case .overdue(.none, ageSeconds: _):
      return ProbeFace(
        light: .attention, word: "No answer", detail: neverAnswered, lead: nil, reasons: [],
        slowNote: nil)
    case .overdue(.some(let value), ageSeconds: _):
      let when = time(of: value, now: now, calendar: calendar)
      let lead = "No answer since \(when)"
      return ProbeFace(
        light: value.light.rank < Light.attention.rank ? value.light : .attention,
        word: "No answer", detail: "\(lead): \(value.summary)", lead: lead,
        reasons: value.reasons, slowNote: nil)
    }
  }

  /// When `value` was given, in the kit's words.
  private static func time<Value: ProbeAnswer>(
    of value: Value, now: Date, calendar: Calendar
  ) -> String {
    // The state reader dates every answer it holds; the fallback is for one built by hand.
    value.answeredAt.map { StatusTime.text($0, now: now, calendar: calendar) }
      ?? "an earlier check"
  }
}
