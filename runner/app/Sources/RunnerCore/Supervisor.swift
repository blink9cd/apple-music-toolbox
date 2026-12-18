// The runner's whole decision, with each real-host step injected, so the executable is a
// thin wiring of live pieces into this one tested function.

/// Starts and waits on one child process. The live implementation uses `posix_spawn`,
/// never `exec`: the runner must stay the process macOS holds responsible.
public protocol Spawner {
  /// Start `argv` (its first element is the program's path) with exactly `environment`,
  /// each entry `NAME=value` as raw bytes, passed unchanged; returns the child's pid.
  func spawn(_ argv: [String], environment: [[UInt8]]) throws(RunnerError) -> Int32
  /// Wait for `pid` to end; returns its wait status.
  func wait(_ pid: Int32) -> Int32
}

/// What the runner was started with: its arguments after the program name, and its
/// environment, each entry `NAME=value` as the raw bytes `environ` holds, which need not
/// be UTF-8.
public struct Launch: Equatable, Sendable {
  public let arguments: [String]
  public let environment: [[UInt8]]

  public init(arguments: [String], environment: [[UInt8]] = []) {
    self.arguments = arguments
    self.environment = environment
  }
}

/// Runs one allowlisted script under its interpreter and returns the runner's exit code.
public enum Supervisor {
  /// Parse the launch's arguments, verify the bundle, load and check the allowlist, spawn
  /// `[python, "-s", script] + rest` with the launch's environment scrubbed to what a child
  /// may have (`ChildEnvironment`), wait, and map the child's status. The `-s` flag blocks
  /// user site-packages so a caller-supplied `HOME` cannot inject `.pth` files or modules.
  /// The self-check runs before the allowlist is read, because only a verified bundle's
  /// Info.plist is trusted. Each refusal or failure is one `report("ERROR: ...")` line and
  /// its exit code.
  public static func run(
    _ launch: Launch, allowlist: () -> Allowlist?, selfCheck: () -> Bool,
    spawner: any Spawner, report: (String) -> Void
  ) -> Int32 {
    do throws(RunnerError) {
      let call = try Arguments.parse(launch.arguments)
      guard selfCheck() else { throw .selfCheckFailed }
      guard let list = allowlist() else { throw .allowlistUnreadable }
      try list.check(python: call.python, script: call.script)
      let pid = try spawner.spawn(
        [call.python, "-s", call.script] + call.rest,
        environment: ChildEnvironment.scrub(launch.environment))
      return ExitStatus.code(waitStatus: spawner.wait(pid))
    } catch {
      report("ERROR: \(error.message)")
      return error.exitCode
    }
  }
}
