// Acknowledge, Undo, and Acknowledge all for the JOBS rows.
//
// Excluded from coverage as a real-host seam: it keeps what the user clicked; what an
// acknowledgment covers is ToolboxCore's and the kit's, tested there, and the clicks are
// exercised by ToolboxLiveSmokeTests.
import MenubarKitCore
import ToolboxCore

extension AppState {
  /// Acknowledge every problem of `row` that still needs a look.
  func acknowledge(_ row: JobRow) {
    change { $0.acknowledge(row.active) }
  }

  /// Show the acknowledged problems of `row` again.
  func undoAcknowledge(_ row: JobRow) {
    change { acknowledgments in
      for problem in row.acknowledged { acknowledgments.undo(problem.id) }
    }
  }

  /// Acknowledge every problem the Runner and JOBS rows show.
  func acknowledgeAll() {
    let runnerActive = menu.runner?.active ?? []
    change { $0.acknowledge(runnerActive + menu.jobs.flatMap(\.active)) }
  }

  private func change(_ body: (inout Acknowledgments) -> Void) {
    seams.acknowledgments.update(&acknowledgments, body)
    rebuildMenu()
  }
}
