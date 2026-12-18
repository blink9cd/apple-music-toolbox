import Testing

@testable import RunnerCore

/// What launchd gives a job's agent, with the PATH a job's installer bakes in: every entry
/// a scheduled run starts with. The values are invented.
let launchdEntries = [
  "PATH=/v/bin:/usr/bin:/bin", "HOME=/h", "USER=u", "LOGNAME=u", "SHELL=/bin/zsh",
  "TMPDIR=/t/", "SSH_AUTH_SOCK=/s/agent", "XPC_FLAGS=0x0", "XPC_SERVICE_NAME=x",
  "__CF_USER_TEXT_ENCODING=0x1F5:0x0:0x0",
]

/// `entries` as the raw bytes `environ` holds, which is what `scrub` takes and returns.
func bytes(_ entries: [String]) -> [[UInt8]] {
  entries.map { Array($0.utf8) }
}

/// What `scrub` keeps of `entries`, each written as text for readability.
func scrubbed(_ entries: [String]) -> [[UInt8]] {
  ChildEnvironment.scrub(bytes(entries))
}

let pinnedPath = "PATH=/usr/bin:/bin:/usr/sbin:/sbin"

@Test func keepsTheVariablesAScheduledJobNeeds() {
  #expect(
    scrubbed(launchdEntries)
      == bytes([
        "HOME=/h", "USER=u", "LOGNAME=u", "TMPDIR=/t/",
        "SSH_AUTH_SOCK=/s/agent", "__CF_USER_TEXT_ENCODING=0x1F5:0x0:0x0",
        pinnedPath,
      ]))
}

@Test func passesAValueThatIsNotUTF8ByteForByte() {
  // 0xFF and a lone continuation byte are not UTF-8; decoding them would alter the value.
  let entry = Array("HOME=/h".utf8) + [0xFF, 0x80, 0x41]
  #expect(ChildEnvironment.scrub([entry]) == [entry, Array(pinnedPath.utf8)])
}

@Test func dropsANameThatIsNotASCII() {
  // "HOMÉ" in UTF-8, and a name holding a byte that is not UTF-8 at all.
  let accented = Array("HOM".utf8) + [0xC3, 0x89] + Array("=/x".utf8)
  let invalid = Array("LC_".utf8) + [0xFF] + Array("=C".utf8)
  #expect(ChildEnvironment.scrub([accented, invalid]) == bytes([pinnedPath]))
}

@Test func keepsTheLocaleVariables() {
  let entries = ["LANG=en_US.UTF-8", "LC_ALL=C", "LC_CTYPE=UTF-8"]
  #expect(scrubbed(entries) == bytes(entries + [pinnedPath]))
}

@Test func dropsEveryPythonVariable() {
  let entries = [
    "PYTHONPATH=/x", "PYTHONSTARTUP=/x/s.py", "PYTHONHOME=/x", "PYTHONINSPECT=1",
    "PYTHONSAFEPATH=", "PYTHONUSERBASE=/x", "__PYVENV_LAUNCHER__=/x/python", "HOME=/h",
  ]
  #expect(scrubbed(entries) == bytes(["HOME=/h", pinnedPath]))
}

@Test func dropsEveryDynamicLoaderVariable() {
  let entries = [
    "DYLD_INSERT_LIBRARIES=/x.dylib", "DYLD_LIBRARY_PATH=/x", "DYLD_FRAMEWORK_PATH=/x",
    "PATH=/tmp/evil",
  ]
  #expect(scrubbed(entries) == bytes([pinnedPath]))
}

@Test func dropsWhatNoListNames() {
  let entries = ["GIT_DIR=/x", "XDG_CONFIG_HOME=/x", "TERM=xterm", "RUNNER_LIVE=1"]
  #expect(scrubbed(entries) == bytes([pinnedPath]))
}

@Test func matchesNamesExactlyAndCaseSensitively() {
  // A name that only starts with an allowed one, or differs in case, is another variable.
  let entries = ["HOMEDIR=/x", "home=/x", "PATH_EXTRA=/x", "lc_all=C"]
  #expect(scrubbed(entries) == bytes([pinnedPath]))
}

@Test func dropsAnEntryWithNoNameOrNoEquals() {
  #expect(scrubbed(["HOME", "=HOME=/h", ""]) == bytes([pinnedPath]))
}

@Test func keepsAnEmptyValueAndEqualsInsideAValue() {
  let entries = ["HOME=", "LANG=a=b"]
  #expect(scrubbed(entries) == bytes(entries + [pinnedPath]))
}

@Test func theForbiddenListWinsOverAWidenedAllowlist() {
  // Each forbidden name, were it allowed, still does not pass.
  for name in ["PYTHONPATH", "PYTHONSTARTUP", "DYLD_INSERT_LIBRARIES", "__PYVENV_LAUNCHER__"] {
    #expect(ChildEnvironment.isForbidden(name))
    #expect(!ChildEnvironment.passes(name, allowed: { _ in true }))
  }
  #expect(ChildEnvironment.passes("HOME", allowed: { _ in true }))
}

@Test func noAllowedNameIsAlsoForbidden() {
  // The two lists must not overlap, or an allowed variable would silently never pass.
  for name in ChildEnvironment.allowedNames { #expect(!ChildEnvironment.isForbidden(name)) }
  for prefix in ChildEnvironment.allowedPrefixes {
    #expect(!ChildEnvironment.isForbidden(prefix))
  }
}
