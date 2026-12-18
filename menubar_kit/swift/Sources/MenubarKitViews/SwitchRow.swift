// One switch row: a name and a sliding switch.
//
// Excluded from coverage as a real-host seam: it only draws its inputs and forwards a flip.
import SwiftUI

/// One switch: a standard macOS sliding switch at the row's trailing end, its name as the
/// switch's label. Disabled while its command runs; its tooltip is the line a failed
/// command left.
public struct SwitchRow: View {
  private let name: String
  private let isOn: Bool
  private let pending: Bool
  private let failure: String?
  private let action: () -> Void

  /// A switch named `name` showing `isOn`. While `pending` it is disabled, and a `failure`
  /// line shows as its tooltip. `action` runs on a flip.
  public init(
    name: String, isOn: Bool, pending: Bool, failure: String?, action: @escaping () -> Void
  ) {
    self.name = name
    self.isOn = isOn
    self.pending = pending
    self.failure = failure
    self.action = action
  }

  public var body: some View {
    // The switch shows what the tool last said, never the click: flipping it runs the
    // command, and the row turns over only once the tool's next answer says so.
    Toggle(isOn: Binding(get: { isOn }, set: { _ in action() })) {
      Text(verbatim: name).lineLimit(1)
        // The label takes the row's spare width, so the switch sits at the trailing end.
        .frame(maxWidth: .infinity, alignment: .leading)
    }
    .toggleStyle(.switch)
    .controlSize(.mini)
    .padding(.horizontal, 10).padding(.vertical, 3)
    .disabled(pending)
    .help(Text(verbatim: failure ?? ""))
  }
}
