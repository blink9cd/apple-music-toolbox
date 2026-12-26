// Run Now for the scheduled jobs, followed until launchd says the job ended.
//
// Excluded from coverage as a real-host seam: orchestrates CommandRunner callbacks;
// exercised by ToolboxLiveSmokeTests over a scripted runner. What an answer means is
// ToolboxCore's JobRun, tested there.
import Foundation
import MenubarKitCore
import ToolboxCore

/// One run being followed.
struct FollowedRun {
  let label: String
  /// Whether the job is known to have started: launchctl said so, or it was seen running.
  var startConfirmed: Bool
  /// When launchd last gave a clear answer, on the tray's awake clock.
  var lastClear: Double
}

extension AppState {
  /// Run an installed scheduled job now via `menubar.py --mode kickstart`. It stays pending
  /// until the job has ended, not only until its start was accepted.
  func kickstart(label: String) {
    let key = Self.kickstartKey(label)
    guard let loaded, !pending.contains(key) else { return }
    pending.insert(key)
    failures[key] = nil
    seams.runner.run(ToolboxCommands.kickstart(loaded, label: label)) { [weak self] outcome in
      guard let self else { return }
      let wasSlow = ToolboxCommands.wasSlow(outcome)
      if !wasSlow, let failure = ToolboxCommands.commandFailure(for: outcome) {
        pending.remove(key)
        failures[key] = failure
        return
      }
      follow(FollowedRun(label: label, startConfirmed: !wasSlow, lastClear: seams.clock.now))
    }
  }

  /// Ask launchd about the run, and again every few seconds until it has ended.
  private func follow(_ run: FollowedRun) {
    seams.runner.run(JobRun.command(uid: seams.uid, label: run.label)) { [weak self] outcome in
      guard let self else { return }
      var run = run
      switch JobRun.standing(outcome) {
      case .ended(let ending):
        let job = standing.snapshot?.jobs.first { $0.label == run.label }?.id
        finish(
          run,
          note: JobRun.note(
            ending, job: job ?? Self.jobIDs[run.label] ?? "", startConfirmed: run.startConfirmed))
        return
      case .running:
        run.startConfirmed = true
        run.lastClear = seams.clock.now
      case .unclear:
        if seams.clock.now - run.lastClear >= JobRun.unclearLimitSeconds {
          finish(run, note: JobRun.lostTrack)
          return
        }
      }
      let next = run
      runTimers[run.label] = seams.clock.once(after: JobRun.pollSeconds) { [weak self] in
        self?.follow(next)
      }
    }
  }

  private func finish(_ run: FollowedRun, note: String?) {
    let key = Self.kickstartKey(run.label)
    runTimers[run.label] = nil
    pending.remove(key)
    failures[key] = note
    refreshAfterRun()
  }

  /// Clear a Run Now note that has been read.
  func clearFailure(_ key: String) { failures[key] = nil }

  /// The id of each job that can be run, for a run that ends before any state was read.
  private static let jobIDs = [
    ToolboxSettings.backupLabel: "backup_check",
    ToolboxSettings.curationLabel: "curation_export",
    ToolboxSettings.baselineLabel: "play_count_baseline",
  ]
}
