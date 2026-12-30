// The menu-bar application entry point: hosts the window-style MenuBarExtra with the native
// template glyph and MenuView. Finder, Login Items, and Dock icons come from the bundled
// AppIcon.icns.
//
// Excluded from coverage as a real-host seam: SwiftUI and AppKit lifecycle only.
import AppKit
import MenubarKitCore
import MenubarKitViews
import SwiftUI
import ToolboxLive

private let standaloneMenuWindowID = "standalone-menu"

/// App delegate that opens the standalone menu window when reopened from Spotlight or
/// Applications.
@MainActor
private final class AppleMusicToolboxAppDelegate: NSObject, NSApplicationDelegate {
  let state = AppState.live()
  var openStandaloneMenu: (@MainActor () -> Void)?
  private let fallbackMenuWindow = StandaloneMenuWindowController()

  func applicationDidFinishLaunching(_ notification: Notification) {
    guard !LaunchContext.isLaunchAgent() else { return }
    showStandaloneMenu()
  }

  func applicationShouldHandleReopen(
    _ sender: NSApplication, hasVisibleWindows flag: Bool
  ) -> Bool {
    showStandaloneMenu()
    return true
  }

  private func showStandaloneMenu() {
    if let openStandaloneMenu {
      openStandaloneMenu()
      NSApp.activate()
    } else {
      fallbackMenuWindow.show { MenuView(state: state) }
    }
  }
}

/// Observes `AppState` for the menu-bar icon and registers `openWindow` for reopen handling.
private struct ToolboxBarLabelView: View {
  @ObservedObject var state: AppState
  let onRegisterOpenWindow: @MainActor (@escaping @MainActor () -> Void) -> Void
  @Environment(\.openWindow) private var openWindow

  var body: some View {
    BarLabelImage(state: state.bar, template: BarLabel.template, spoken: state.barSpoken)
      .onAppear {
        onRegisterOpenWindow { openWindow(id: standaloneMenuWindowID) }
      }
  }
}

/// Apple Music Toolbox menu-bar app.
struct AppleMusicToolboxApp: App {
  @NSApplicationDelegateAdaptor(AppleMusicToolboxAppDelegate.self) private var delegate

  var body: some Scene {
    MenuBarExtra {
      MenuView(state: delegate.state)
    } label: {
      ToolboxBarLabelView(state: delegate.state) { opener in
        delegate.openStandaloneMenu = opener
      }
    }
    .menuBarExtraStyle(.window)

    Window("Apple Music Toolbox Menu", id: standaloneMenuWindowID) {
      MenuView(state: delegate.state)
        .environment(\.inStandaloneWindow, true)
    }
    .defaultSize(
      width: StandaloneMenuWindowController.defaultSize.width,
      height: StandaloneMenuWindowController.defaultSize.height)

    Window("Apple Music Toolbox", id: ToolboxWindow.id) {
      ToolboxWindowView(state: delegate.state)
    }
    .defaultSize(width: 940, height: 680)
  }
}

AppleMusicToolboxApp.main()
