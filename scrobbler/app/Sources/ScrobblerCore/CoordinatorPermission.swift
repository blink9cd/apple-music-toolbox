/// Where the coordinator stands on the system's permission to script Music.
enum Permission {
  /// Not asked yet, or not since Music was last gone or a read timed out: asking may
  /// raise the prompt.
  case unknown
  /// The last request failed, which came without a prompt; asked again at the next
  /// notice or poll.
  case unsettled
  /// A request is in flight; it may be waiting on the user.
  case asking
  /// Reads may run.
  case granted
  /// The system refused; asked again at the next notice or poll.
  case denied
}
