// Shared workflow result view and native file pickers for ``WorkflowsTab``.
import AppKit
import SwiftUI
import ToolboxCore

struct WorkflowOutputView: View {
  @ObservedObject var state: AppState
  let kind: WorkflowKind

  var body: some View {
    if let err = state.panel.workflowErrors[kind], state.panel.workflowResults[kind] == nil {
      HStack {
        Text(err).font(.caption).foregroundStyle(.red)
        Spacer()
        Button("Dismiss") { state.clearWorkflowError(kind) }.buttonStyle(.link)
      }
    }
    if let result = state.panel.workflowResults[kind] {
      VStack(alignment: .leading, spacing: 4) {
        Divider()
        HStack {
          let icon =
            result.succeeded
            ? "checkmark.circle.fill"
            : (result.hasFindings ? "exclamationmark.triangle.fill" : "xmark.octagon.fill")
          let color: Color = result.succeeded ? .green : (result.hasFindings ? .orange : .red)
          Image(systemName: icon).foregroundStyle(color)
          Text(result.summary).font(.callout.bold())
          Spacer()
          if let path = result.outputPath, result.canOpenOutput {
            Button("Open Output") { state.openFile(path) }.buttonStyle(.link)
          }
          Button("Clear") { state.clearWorkflowResult(kind) }.buttonStyle(.link)
        }
        if let imp = result.importResult {
          let icon = imp.succeeded ? "arrow.down.circle.fill" : "exclamationmark.triangle.fill"
          HStack {
            Image(systemName: icon).foregroundStyle(imp.succeeded ? .green : .orange)
            Text("listensmith import: \(imp.summary)").font(.caption)
          }
        }
        let logText = [result.stdout, result.stderr]
          .filter { !$0.isEmpty }
          .joined(separator: "\n")
        if !logText.isEmpty {
          ScrollView {
            Text(logText)
              .font(.caption.monospaced())
              .frame(maxWidth: .infinity, alignment: .leading)
              .textSelection(.enabled)
          }
          .frame(maxHeight: 140)
          .padding(6)
          .background(Color.secondary.opacity(0.08))
          .clipShape(RoundedRectangle(cornerRadius: 6))
        }
      }
    }
  }
}

enum WorkflowFilePickers {
  @MainActor
  static func pickDirectory() -> String? {
    let panel = NSOpenPanel()
    panel.canChooseDirectories = true
    panel.canChooseFiles = false
    panel.allowsMultipleSelection = false
    return panel.runModal() == .OK ? panel.url?.path : nil
  }

  @MainActor
  static func pickFile() -> String? {
    let panel = NSOpenPanel()
    panel.canChooseDirectories = false
    panel.canChooseFiles = true
    panel.allowsMultipleSelection = false
    return panel.runModal() == .OK ? panel.url?.path : nil
  }

  @MainActor
  static func pickSavePath(defaultName: String) -> String? {
    let panel = NSSavePanel()
    panel.nameFieldStringValue = defaultName
    return panel.runModal() == .OK ? panel.url?.path : nil
  }
}
