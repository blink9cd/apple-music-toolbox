import Foundation
import MenubarKitCore

/// What a job's row says of its problems. One click on the row takes every problem that still
/// needs a look, so the row says how many there are, and its tooltip has them all.
struct RowWords {
  /// The most of the first problem's words shown before a count, which the row's two lines
  /// must have room for.
  private static let firstLimit = 80

  /// The problems that still need a look.
  let active: [Problem]
  /// The problems that were acknowledged.
  let acknowledged: [Problem]
  /// The row's line.
  let detail: String
  /// The row's tooltip, nil when there is nothing to add.
  let help: String?

  /// The words for `standing`, how the job `job` stands, whose face is `face`.
  init(
    job: String, standing: Standing<JobSnapshot>, face: ProbeFace,
    acknowledgments: Acknowledgments
  ) {
    let all = standing.named(of: job)
    let looked = all.filter { !acknowledgments.suppresses($0.problem) }
    let known = all.filter { acknowledgments.suppresses($0.problem) }
    active = looked.map(\.problem)
    acknowledged = known.map(\.problem)
    // Undo takes back every acknowledged problem at once, so a quiet row counts those.
    let shown = looked.isEmpty ? known : looked
    if let first = shown.first {
      let isLate = standing.isOverdue && first.problem == all.first?.problem
      // The whole of what is wrong is that the answer is old: its line says what it was.
      let whole = isLate && all.count == 1
      let text = whole ? face.detail : Self.first(first.text, isLate: isLate, lead: face.lead)
      detail = Self.counted(text, more: shown.count - 1)
    } else {
      detail = face.detail
    }
    let unsaid = shown.map(\.text).filter { !face.reasons.contains($0) }
    let lines = unsaid + face.reasons + [face.slowNote].compactMap { $0 }
    help = lines.isEmpty ? nil : lines.joined(separator: "\n")
  }

  /// The first problem's words after when its answer was given. A late answer is itself the
  /// problem, so then the time says it all.
  static func first(_ text: String, isLate: Bool, lead: String?) -> String {
    guard let lead else { return text }
    return isLate ? lead : "\(lead): \(text)"
  }

  /// `text`, cut to leave room for how many problems there are beside it.
  static func counted(_ text: String, more: Int) -> String {
    guard more > 0 else { return text }
    let cut = text.count > firstLimit ? "\(text.prefix(firstLimit))…" : text
    return "\(cut), and \(more) more"
  }
}
