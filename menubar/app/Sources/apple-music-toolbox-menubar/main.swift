// The menu-bar application entry point: hosts the window-style MenuBarExtra with the native
// template glyph and MenuView. Finder, Login Items, and Dock icons come from the bundled
// AppIcon.icns.
//
// Excluded from coverage as a real-host seam: SwiftUI and AppKit lifecycle only.
import MenubarKitViews
import SwiftUI
import ToolboxLive

/// Apple Music Toolbox menu-bar app.
struct AppleMusicToolboxApp: App {
  @StateObject private var state = AppState.live()

  var body: some Scene {
    MenuBarExtra {
      MenuView(state: state)
    } label: {
      BarLabelImage(state: state.bar, template: BarLabel.template, spoken: state.barSpoken)
    }
    .menuBarExtraStyle(.window)
  }
}

AppleMusicToolboxApp.main()
