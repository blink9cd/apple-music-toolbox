import Foundation
import RunnerCore
import Testing

@testable import RunnerLive

/// A temporary folder holding planted Python code, and the shell script a child runs.
/// The startup file and the `sitecustomize` module each leave a marker file when run, so
/// a marker's presence is proof the interpreter ran planted code. The child's own command
/// leaves a third, so its presence proves the interpreter started at all.
struct PlantedPython {
  /// The interpreter the planted code targets: macOS's own, so the test needs no other.
  static let python = "/usr/bin/python3"

  let folder: URL
  /// Run as the child: starts the interpreter interactively on an empty input, which runs
  /// `PYTHONSTARTUP`, then on a one-line command, which imports `sitecustomize` from
  /// `PYTHONPATH` and then leaves `interpreterMarker`. It exits 0 either way, so the
  /// markers, not the exit code, say what ran.
  var script: URL { folder.appendingPathComponent("child.sh") }
  var startupMarker: URL { folder.appendingPathComponent("startup_ran") }
  var siteMarker: URL { folder.appendingPathComponent("site_ran") }
  var interpreterMarker: URL { folder.appendingPathComponent("interpreter_ran") }

  /// The variables a caller plants to make the interpreter run the code here.
  var planted: [String] {
    [
      "PYTHONSTARTUP=\(folder.appendingPathComponent("startup.py").path)",
      "PYTHONPATH=\(folder.appendingPathComponent("site").path)",
      "HOME=\(folder.path)",
    ]
  }

  init() throws {
    folder = FileManager.default.temporaryDirectory
      .appendingPathComponent("runner-live-\(UUID().uuidString)")
    let site = folder.appendingPathComponent("site")
    try FileManager.default.createDirectory(at: site, withIntermediateDirectories: true)
    try Self.write(
      Self.touching(startupMarker) + "\n", to: folder.appendingPathComponent("startup.py"))
    try Self.write(
      Self.touching(siteMarker) + "\n", to: site.appendingPathComponent("sitecustomize.py"))
    let python = Self.python
    let command = Self.touching(interpreterMarker)
    try Self.write(
      """
      \(python) -i < /dev/null > /dev/null 2>&1
      \(python) -c '\(command)' > /dev/null 2>&1
      exit 0

      """, to: script)
  }

  /// One line of Python that creates `marker`. It holds no single quote, so the child
  /// script can pass it to `-c` in single quotes.
  static func touching(_ marker: URL) -> String {
    "open(\(String(reflecting: marker.path)), \"w\").close()"
  }

  static func write(_ text: String, to file: URL) throws {
    try text.write(to: file, atomically: true, encoding: .utf8)
  }

  /// Whether `marker` was left by planted code.
  func ran(_ marker: URL) -> Bool {
    FileManager.default.fileExists(atPath: marker.path)
  }

  /// Run the child script with exactly `environment` through Foundation, not the runner:
  /// the control that shows the planted code does run when nothing scrubs the variables.
  func runUnscrubbed(_ environment: [String]) throws -> Int32 {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/bin/sh")
    process.arguments = [script.path]
    process.environment = Dictionary(
      uniqueKeysWithValues: environment.map { entry in
        let parts = entry.split(separator: "=", maxSplits: 1)
        return (String(parts[0]), String(parts[1]))
      })
    try process.run()
    process.waitUntilExit()
    return process.terminationStatus
  }

  /// Run `script` under /bin/sh through the runner's own supervisor and live spawner,
  /// started with `environment`, as the app is.
  static func runThroughRunner(script: String, environment: [String]) -> (Int32, [String]) {
    runThroughRunner(script: script, rawEnvironment: environment.map { Array($0.utf8) })
  }

  /// `runThroughRunner(script:environment:)` with each entry as the raw bytes `environ`
  /// holds, which need not be UTF-8. Spawns `Self.python` (because `Supervisor` passes
  /// `-s`, which isolates Python user site-packages) with a tiny trampoline that execs
  /// `/bin/sh` on `script`.
  static func runThroughRunner(
    script: String, rawEnvironment environment: [[UInt8]]
  ) -> (Int32, [String]) {
    let trampoline = URL(fileURLWithPath: script).deletingLastPathComponent()
      .appendingPathComponent("exec-\(UUID().uuidString).py")
    let source = "import os, sys\nos.execv('/bin/sh', ['/bin/sh', sys.argv[1]])\n"
    try? Self.write(source, to: trampoline)
    defer { try? FileManager.default.removeItem(at: trampoline) }
    let spawner = PosixSpawner()
    defer { spawner.forwarder.disarm() }
    var reported: [String] = []
    let code = Supervisor.run(
      Launch(
        arguments: ["--python", Self.python, "--script", trampoline.path, "--", script],
        environment: environment),
      allowlist: { Allowlist(python: Self.python, scripts: [trampoline.path]) },
      selfCheck: { true }, spawner: spawner, report: { reported.append($0) })
    return (code, reported)
  }

  func remove() {
    try? FileManager.default.removeItem(at: folder)
  }
}

extension RunnerLiveSuite {
  @Suite struct LiveEnvironmentTests {
    @Test(.enabled(if: liveSwitchOn))
    func plantedPythonCodeRunsWhenNothingScrubsTheEnvironment() throws {
      // The control: without it, the next test's absent markers would prove nothing.
      let plant = try PlantedPython()
      defer { plant.remove() }
      #expect(try plant.runUnscrubbed(plant.planted) == 0)
      #expect(plant.ran(plant.startupMarker))
      #expect(plant.ran(plant.siteMarker))
      #expect(plant.ran(plant.interpreterMarker))
    }

    @Test(.enabled(if: liveSwitchOn))
    func aChildStartedWithAPlantedPythonStartupDoesNotRunIt() throws {
      let plant = try PlantedPython()
      defer { plant.remove() }
      let (code, reported) = PlantedPython.runThroughRunner(
        script: plant.script.path, environment: plant.planted)
      #expect(code == 0)
      #expect(reported.isEmpty)
      // The interpreter did start under the scrubbed environment, so the absent markers
      // below mean it ran nothing planted, not that it never ran.
      #expect(plant.ran(plant.interpreterMarker))
      #expect(!plant.ran(plant.startupMarker))
      #expect(!plant.ran(plant.siteMarker))
    }

    @Test(.enabled(if: liveSwitchOn))
    func theAllowedVariablesReachTheChildAndNoOthers() throws {
      let plant = try PlantedPython()
      defer { plant.remove() }
      let check = plant.folder.appendingPathComponent("check.sh")
      // Exit 0 only when HOME and LC_ALL arrived as set and the other two did not arrive.
      try PlantedPython.write(
        """
        test "$HOME" = "\(plant.folder.path)" || exit 10
        test "$LC_ALL" = "C" || exit 11
        test -z "${PYTHONPATH+set}" || exit 12
        test -z "${RUNNER_LIVE_PROBE+set}" || exit 13
        exit 0

        """, to: check)
      let sent = ["HOME=\(plant.folder.path)", "LC_ALL=C", "PYTHONPATH=/x", "RUNNER_LIVE_PROBE=1"]
      let (code, _) = PlantedPython.runThroughRunner(script: check.path, environment: sent)
      #expect(code == 0)
    }

    @Test(.enabled(if: liveSwitchOn))
    func anAllowedValueThatIsNotUTF8ReachesTheChildByteForByte() throws {
      let plant = try PlantedPython()
      defer { plant.remove() }
      let out = plant.folder.appendingPathComponent("value")
      let echo = plant.folder.appendingPathComponent("echo.sh")
      try PlantedPython.write("printf %s \"$LC_RUNNER_BYTES\" > \"\(out.path)\"\n", to: echo)
      // 0xFF and a lone continuation byte: decoding them as UTF-8 would replace both.
      let value: [UInt8] = [0xFF, 0x80, 0x41]
      // Set in this process, so the value also passes through `inheritedEnvironment`.
      let cValue = value.map { CChar(bitPattern: $0) } + [0]
      #expect(setenv("LC_RUNNER_BYTES", cValue, 1) == 0)
      defer { unsetenv("LC_RUNNER_BYTES") }
      let inherited = PosixSpawner.inheritedEnvironment()
      #expect(inherited.contains(Array("LC_RUNNER_BYTES=".utf8) + value))
      let (code, _) = PlantedPython.runThroughRunner(script: echo.path, rawEnvironment: inherited)
      #expect(code == 0)
      #expect(try Array(Data(contentsOf: out)) == value)
    }
  }
}
