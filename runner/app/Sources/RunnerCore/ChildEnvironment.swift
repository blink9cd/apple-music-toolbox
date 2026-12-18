// The environment the runner hands its child. Whoever starts the app chooses the app's
// environment, and a variable such as PYTHONPATH chooses code the interpreter then runs,
// so the child gets an allowlist of the variables a scheduled Python job needs, never the
// caller's whole set. A second list, of names no widening of the first may pass, holds the
// variables that point an interpreter or the dynamic loader at other code.

/// Decides which of the runner's environment entries reach its child.
public enum ChildEnvironment {
  /// The names passed through. Each is one a scheduled job reads, or one launchd sets for
  /// every agent that a tool the job starts reads; `runner.md` gives each one's reason.
  static let allowedNames: Set<String> = [
    "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "SSH_AUTH_SOCK",
    "__CF_USER_TEXT_ENCODING",
  ]
  /// Fixed `PATH` handed to every child. Caller-supplied `PATH` is dropped so a local caller
  /// cannot shadow system tools (such as `osascript` or `ps`) under the runner's TCC grants.
  static let pinnedPath = Array("PATH=/usr/bin:/bin:/usr/sbin:/sbin".utf8)
  /// Prefixes whose every name passes: the locale categories, which name text conventions.
  static let allowedPrefixes = ["LC_"]
  /// Never passed, whatever the lists above hold: every `PYTHON` variable (`PYTHONPATH`,
  /// `PYTHONSTARTUP`, `PYTHONHOME`, `PYTHONINSPECT` and the rest), and every `DYLD_` one,
  /// which loads or redirects libraries in the child.
  static let forbiddenPrefixes = ["PYTHON", "DYLD_"]
  /// Never passed either: a macOS framework Python reads this to choose its own program
  /// path, and with it the virtual environment whose packages it imports.
  static let forbiddenNames: Set<String> = ["__PYVENV_LAUNCHER__"]

  /// The byte `=`, which ends an entry's name.
  static let equalsSign = UInt8(ascii: "=")

  /// The entries of `entries`, each `NAME=value` as the raw bytes `environ` holds, that
  /// the child receives, in their order and unchanged, followed by the pinned `PATH`: only
  /// the name is read, so a value that is not UTF-8 passes byte for byte. An entry with no
  /// `=`, an empty name, or a name that is not ASCII is dropped.
  public static func scrub(_ entries: [[UInt8]]) -> [[UInt8]] {
    entries.filter { entry in name(of: entry).map { passes($0) } ?? false } + [pinnedPath]
  }

  /// The name in `entry`, the bytes before its first `=`, as text; nil with no `=`, no
  /// name, or a byte outside ASCII, so the text is exactly the bytes. Every listed name is
  /// ASCII, so a name that is not could never pass.
  static func name(of entry: [UInt8]) -> String? {
    guard let equals = entry.firstIndex(of: equalsSign), equals != 0 else { return nil }
    let name = entry[..<equals]
    guard name.allSatisfy({ $0 < 0x80 }) else { return nil }
    return String(name.map { Character(Unicode.Scalar($0)) })
  }

  /// Whether a variable `name` reaches the child: `allowed` says so and no forbidden list
  /// names it. `allowed` is the allowlist; a test widens it to prove the forbidden lists win.
  static func passes(_ name: String, allowed: (String) -> Bool = isAllowed) -> Bool {
    !isForbidden(name) && allowed(name)
  }

  /// Whether the allowlist names `name`, exactly or by one of its prefixes.
  static func isAllowed(_ name: String) -> Bool {
    allowedNames.contains(name) || allowedPrefixes.contains { name.hasPrefix($0) }
  }

  /// Whether `name` is one no child may receive.
  static func isForbidden(_ name: String) -> Bool {
    forbiddenNames.contains(name) || forbiddenPrefixes.contains { name.hasPrefix($0) }
  }
}
