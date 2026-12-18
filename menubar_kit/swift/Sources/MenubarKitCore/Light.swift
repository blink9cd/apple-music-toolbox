import Foundation

/// How one health row reads: the light a tray draws beside an agent or check.
public enum Light: Sendable, Equatable {
  /// Healthy: green.
  case good
  /// Needs a look: orange.
  case attention
  /// Ran and failed: red.
  case failed
  /// Cannot be judged: gray.
  case unknown
  /// Something was found, such as a new fuzz finding or a believed lead: blue. Not an
  /// error and not a warning, so it ranks below both and below `unknown`.
  case finding
  /// Switched off: a hollow gray ring.
  case off

  /// What VoiceOver reads for the light's dot.
  public var spokenName: String {
    switch self {
    case .good: "healthy"
    case .attention: "needs a look"
    case .failed: "failed"
    case .unknown: "cannot judge"
    case .finding: "finding"
    case .off: "switched off"
    }
  }

  /// How bad the light is, worst first: failed 0, attention 1, unknown 2, finding 3, and
  /// good and off 4. A tray sorts and picks its worst light by this, so every tray ranks
  /// alike.
  public var rank: Int {
    switch self {
    case .failed: 0
    case .attention: 1
    case .unknown: 2
    case .finding: 3
    case .good, .off: 4
    }
  }
}
