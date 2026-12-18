// Closing the menu when one of its items is chosen, as a menu does, and fitting its
// window to its content's height.
//
// Excluded from coverage as a real-host seam: AppKit windows only. A window-style menu-bar
// extra stays open when an item acts without another app taking the focus (a refresh runs a
// command and opens nothing), and an item that hands off to another app closes it only
// because the menu loses focus. So every item closes the menu itself, first. The same extra
// grows to fit its content but never shrinks, so the menu fits its window itself too; the
// one sum in that, the top-anchored frame, is checked by MenubarKitViewsSmokeTests.
import AppKit
import SwiftUI

/// The environment key behind `closeMenu`.
private struct CloseMenuKey: EnvironmentKey {
  static let defaultValue: @MainActor @Sendable () -> Void = {}
}

extension EnvironmentValues {
  /// Close the menu the view is drawn in. `menuBarWindow()` sets it; until then it does
  /// nothing, and a `MenuItem` that closes the menu leaves a window-style extra open.
  public var closeMenu: @MainActor @Sendable () -> Void {
    get { self[CloseMenuKey.self] }
    set { self[CloseMenuKey.self] = newValue }
  }
}

extension View {
  /// Make this view the content of a window-style menu-bar extra's window. Every app MUST
  /// apply it once, to the outermost view of the menu, as in
  /// `MenuBarExtra { MenuContent().menuBarWindow() } label: { ... }`: without it
  /// no `MenuItem` closes the menu.
  ///
  /// It gives the content `width` points and its own height (the window is fitted to it,
  /// keeping the top edge, so a menu that gets shorter does not leave blank space), and sets
  /// `closeMenu` to close this menu's own window.
  public func menuBarWindow(width: CGFloat) -> some View {
    modifier(MenuBarWindow(width: width))
  }

  /// `menuBarWindow(width:)` at every tray's width, `MenuStack.width`.
  public func menuBarWindow() -> some View {
    menuBarWindow(width: MenuStack.width)
  }
}

/// The modifier behind `menuBarWindow(width:)`.
private struct MenuBarWindow: ViewModifier {
  let width: CGFloat
  /// The menu's own window, which every item closes before it acts.
  @State private var window = MenuWindowRef()

  func body(content: Content) -> some View {
    content
      // Its own height whatever the window offers, so the measure below is the content's.
      .fixedSize(horizontal: false, vertical: true)
      .onGeometryChange(for: CGFloat.self) { proxy in
        proxy.size.height
      } action: { [window] height in
        window.fit(contentHeight: height)
      }
      .frame(width: width, alignment: .top)
      .background(MenuWindowReader(ref: window))
      .environment(\.closeMenu, { [window] in window.close() })
  }
}

/// The menu's own window, found from inside it, so an item closes that window and never
/// whichever window happens to be key, and the window follows the content's height.
@MainActor
final class MenuWindowRef {
  /// The window the menu is drawn in, once the menu is on screen. Fitted to the last
  /// measured height as soon as it is known, since the height can be measured first.
  weak var window: NSWindow? {
    didSet { applyFit() }
  }
  /// The content's last measured height, in points; 0 until measured.
  private var contentHeight: CGFloat = 0

  /// Close the menu's window, when there is one.
  func close() {
    window?.close()
  }

  /// Size the menu's window to `contentHeight` points of content, keeping its top edge. A
  /// window-style menu-bar extra grows to fit its content but never shrinks on its own, so a
  /// section that gets shorter would otherwise leave blank space at the bottom.
  func fit(contentHeight: CGFloat) {
    self.contentHeight = contentHeight
    applyFit()
  }

  /// Set the window's frame for the last measured height, when both are known and the frame
  /// differs.
  private func applyFit() {
    guard let window, contentHeight > 0 else { return }
    let content = window.contentRect(forFrameRect: window.frame)
    let size = NSSize(width: content.width, height: contentHeight)
    let wanted = window.frameRect(forContentRect: NSRect(origin: content.origin, size: size))
    let fitted = Self.topAnchored(window.frame, height: wanted.height)
    guard fitted != window.frame else { return }
    window.setFrame(fitted, display: true)
  }

  /// `frame` with its height set to `height` and its top edge kept, so the menu hangs from
  /// the menu bar while it grows or shrinks.
  nonisolated static func topAnchored(_ frame: CGRect, height: CGFloat) -> CGRect {
    CGRect(x: frame.minX, y: frame.maxY - height, width: frame.width, height: height)
  }
}

/// A zero-size view that hands its window to `ref` when it joins one.
struct MenuWindowReader: NSViewRepresentable {
  let ref: MenuWindowRef

  func makeNSView(context: Context) -> ReaderView {
    ReaderView(ref: ref)
  }

  func updateNSView(_ view: ReaderView, context: Context) {
    view.ref = ref
    ref.window = view.window ?? ref.window
  }

  /// The backing view: records its window each time it moves into one.
  final class ReaderView: NSView {
    /// Where the window is recorded.
    var ref: MenuWindowRef

    /// A reader recording into `ref`.
    init(ref: MenuWindowRef) {
      self.ref = ref
      super.init(frame: .zero)
    }

    @available(*, unavailable, message: "made in code only")
    required init?(coder: NSCoder) { nil }

    override func viewDidMoveToWindow() {
      super.viewDidMoveToWindow()
      if let window { ref.window = window }
    }
  }
}
