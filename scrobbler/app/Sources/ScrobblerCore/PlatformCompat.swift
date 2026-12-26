#if !canImport(os)
  import Foundation

  /// Privacy specifier stub matching `OSLogPrivacy` for non-Apple test builds.
  enum LogPrivacy {
    case `public`
    case `private`
  }

  /// String-interpolation message stub accepting `OSLogMessage` privacy arguments on non-Apple builds.
  struct LogMessage: ExpressibleByStringInterpolation {
    struct StringInterpolation: StringInterpolationProtocol {
      init(literalCapacity: Int, interpolationCount: Int) {}
      mutating func appendLiteral(_ literal: String) {}
      mutating func appendInterpolation<T>(_ value: T) {}
      mutating func appendInterpolation<T>(_ value: T, privacy: LogPrivacy) {}
    }

    init(stringLiteral value: String) {}
    init(stringInterpolation: StringInterpolation) {}
  }

  /// No-op logger matching `os.Logger` so `ScrobblerCore` tests compile and run on Linux.
  struct Logger: Sendable {
    init(subsystem: String, category: String) {}
    func info(_ message: LogMessage) {}
    func error(_ message: LogMessage) {}
  }

  /// Minimal `NSLock`-backed equivalent of `os.OSAllocatedUnfairLock` for non-Apple test builds.
  final class OSAllocatedUnfairLock<State>: @unchecked Sendable {
    private let lock = NSLock()
    private var state: State

    init(initialState: State) {
      self.state = initialState
    }

    func withLock<R>(_ body: (inout State) throws -> R) rethrows -> R {
      lock.lock()
      defer { lock.unlock() }
      return try body(&state)
    }
  }
#endif
