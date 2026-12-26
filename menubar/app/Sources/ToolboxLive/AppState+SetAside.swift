// Set Aside and Put Back in the scrobbler's Refused tab.
//
// Excluded from coverage as a real-host seam: orchestrates CommandRunner callbacks;
// exercised by ToolboxLiveSmokeTests over a scripted runner. The scrobbler's own tool moves
// the plays, and deletes none.
import Foundation
import MenubarKitCore
import ToolboxCore

extension AppState {
  /// Set one refused play aside, or every one when `entry` is nil.
  func setAsideRefused(entry: String?) {
    moveRefused(back: false) { ToolboxCommands.setAside($0, entry: entry) }
  }

  /// Put one play that was set aside back, or every one when `entry` is nil.
  func putBackRefused(entry: String? = nil) {
    moveRefused(back: true) { ToolboxCommands.putBack($0, entry: entry) }
  }

  /// Open the refused folder in Finder.
  func openRefusedFolder() {
    guard !panel.refusedDir.isEmpty else { return }
    seams.openPath(panel.refusedDir)
  }

  /// Open the folder of the plays set aside in Finder.
  func openSetAsideFolder() {
    guard let folder = panel.setAsideDir else { return }
    seams.openPath(folder)
  }

  private func moveRefused(back: Bool, _ command: (ToolboxSettings) -> Command) {
    guard let loaded, !panel.movingRefused else { return }
    panel.movingRefused = true
    panel.refusedError = nil
    panel.refusedMessage = nil
    seams.runner.run(command(loaded)) { [weak self] outcome in
      guard let self else { return }
      panel.movingRefused = false
      if ToolboxCommands.wasSlow(outcome) {
        panel.refusedError = RefusedMove.slowNote
      } else if case .exited(_, let output, _) = outcome,
        let done = try? JSONDecoder().decode(RefusedMove.self, from: output)
      {
        panel.refusedError = done.failed.first.map { "\($0.filename): \($0.error)" }
        if !done.moved.isEmpty || done.failed.isEmpty {
          panel.refusedMessage = RefusedMove.note(moved: done.moved.count, back: back)
        }
      } else {
        panel.refusedError =
          ToolboxCommands.commandFailure(for: outcome) ?? "the move gave no readable answer"
      }
      loadRefused(keepingError: true)
      refreshNow()
    }
  }
}
