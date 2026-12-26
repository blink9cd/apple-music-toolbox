import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

/// `launchctl print gui/<uid>/<label>`, cut to the lines around those that are read.
private func printed(_ lines: String...) -> CommandOutcome {
  let text =
    "gui/501/local.example = {\n\tactive count = 0\n\tpath = /tmp/example.plist\n"
    + lines.map { "\t\($0)\n" }.joined() + "\tspawn type = background (5)\n}\n"
  return .exited(code: 0, output: Data(text.utf8), errorTail: "")
}

@Test func onlyLaunchdSayingSoEndsARun() {
  for busy in ["running", "xpcproxy", "spawn scheduled", "some later word"] {
    #expect(JobRun.standing(printed("state = \(busy)", "last exit code = 1")) == .running)
  }
  #expect(JobRun.standing(printed("state = not running", "last exit code = 0")) == .ended(.clean))
  for unclear in [
    printed("runs = 2"), .timedOut, .couldNotStart("x"),
    .exited(code: 1, output: Data(), errorTail: "busy"),
  ] {
    #expect(JobRun.standing(unclear) == .unclear)
  }
  // A nested block's state is not the job's own.
  #expect(JobRun.standing(printed("\tstate = not running")) == .unclear)
}

@Test func aRunThatFailedSaysHow() {
  func ending(_ lines: String...) -> JobRun.Standing {
    let text = (["state = not running"] + lines).map { "\t\($0)\n" }.joined()
    return JobRun.standing(.exited(code: 0, output: Data(text.utf8), errorTail: ""))
  }
  #expect(ending("last exit code = 2") == .ended(.exit(2)))
  #expect(ending("last exit code = 78: EX_CONFIG") == .ended(.exit(78)))
  #expect(ending("last exit code = (never exited)") == .ended(.neverRan))
  #expect(ending() == .ended(.unknown))
  #expect(ending("last exit code = some later words") == .ended(.unknown))
  #expect(
    ending("last terminating signal = Killed: 9", "last exit code = (never exited)")
      == .ended(.signal("Killed: 9")))
  let gone = CommandOutcome.exited(code: 113, output: Data(), errorTail: "Could not find service")
  #expect(JobRun.standing(gone) == .ended(.notLoaded))
}

@Test func eachEndingIsWordedForItsJob() {
  func note(_ ending: JobRun.Ending, _ job: String = "backup_check", started: Bool = true)
    -> String?
  {
    JobRun.note(ending, job: job, startConfirmed: started)
  }
  #expect(note(.clean) == nil)
  #expect(note(.unknown) == nil)
  #expect(note(.exit(1)) == "Ended with a problem found; its row says what (exit code 1)")
  #expect(note(.exit(2)) == "Ended without a verdict; its row says why (exit code 2)")
  #expect(note(.exit(1), "curation_export")?.contains("library changed") == true)
  #expect(note(.exit(2), "curation_export")?.contains("Music") == true)
  #expect(note(.exit(1), "play_count_baseline")?.contains("Baseline refused") == true)
  #expect(note(.exit(2), "play_count_baseline")?.contains("baseline config") == true)
  #expect(note(.exit(9), "curation_export") == "Ended with exit code 9")
  #expect(note(.signal("Killed: 9")) == "Ended by a signal: Killed: 9")
  #expect(note(.notLoaded) == "Not loaded in launchd; switch it off and on in Settings")
  #expect(note(.neverRan) == "It did not start; try again")
  // launchctl ran out of time, so the last ending may be an earlier run's.
  for ending in [JobRun.Ending.clean, .exit(1), .neverRan] {
    #expect(note(ending, started: false) == JobRun.startUnconfirmed)
  }
}

@Test func theRunIsFollowedThroughLaunchctlPrint() {
  let command = JobRun.command(uid: 501, label: "local.example")
  #expect(command.executable == "/bin/launchctl")
  #expect(command.arguments == ["print", "gui/501/local.example"])
  #expect(command.timeoutSeconds == LaunchdOverrides.timeoutSeconds)
}
