// swift-tools-version: 6.0
// Apple Music Toolbox menu-bar tray: unified status for curation export, backup check, and
// play count baseline, native template glyph, tested core, live layer, and executable.
import PackageDescription

let package = Package(
  name: "AppleMusicToolboxMenubar",
  platforms: [.macOS(.v14)],
  products: [
    .executable(name: "apple-music-toolbox-menubar", targets: ["apple-music-toolbox-menubar"])
  ],
  dependencies: [.package(path: "../../menubar_kit/swift")],
  targets: [
    .target(
      name: "ToolboxCore",
      dependencies: [.product(name: "MenubarKitCore", package: "swift")]),
    .target(
      name: "ToolboxLive",
      dependencies: [
        "ToolboxCore",
        .product(name: "MenubarKitCore", package: "swift"),
        .product(name: "MenubarKitViews", package: "swift"),
      ]),
    .executableTarget(
      name: "apple-music-toolbox-menubar",
      dependencies: [
        "ToolboxCore",
        "ToolboxLive",
        .product(name: "MenubarKitCore", package: "swift"),
        .product(name: "MenubarKitViews", package: "swift"),
      ]),
    .testTarget(
      name: "ToolboxCoreTests",
      dependencies: [
        "ToolboxCore",
        .product(name: "MenubarKitCore", package: "swift"),
      ]),
    .testTarget(
      name: "ToolboxLiveSmokeTests",
      dependencies: [
        "ToolboxCore",
        "ToolboxLive",
        .product(name: "MenubarKitCore", package: "swift"),
        .product(name: "MenubarKitViews", package: "swift"),
      ]),
  ]
)
