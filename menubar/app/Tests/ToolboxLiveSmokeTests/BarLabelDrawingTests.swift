import AppKit
import MenubarKitCore
import MenubarKitViews
import Testing
import ToolboxCore

@testable import ToolboxLive

@MainActor
private func bitmap(width: Int, height: Int, _ draw: () -> Void) -> NSBitmapImageRep {
  guard
    let rep = NSBitmapImageRep(
      bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height, bitsPerSample: 8,
      samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
      bytesPerRow: 0, bitsPerPixel: 0)
  else { fatalError("bitmap \(width)x\(height)") }
  let appearance = NSAppearance(named: .aqua) ?? NSAppearance.currentDrawing()
  appearance.performAsCurrentDrawingAppearance {
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    draw()
    NSGraphicsContext.restoreGraphicsState()
  }
  return rep
}

@MainActor
@Test func templateGlyphIsSixteenSquareWithInkAndTransparentCutoutNote() {
  let glyph = BarLabel.template()
  #expect(glyph.size == NSSize(width: 16, height: 16))
  #expect(glyph.isTemplate)
  #expect(glyph.accessibilityDescription == ToolboxSettings.displayName)

  let scale = 8
  let side = Int(ToolboxMark.grid) * scale
  let rep = bitmap(width: side, height: side) {
    glyph.draw(in: NSRect(x: 0, y: 0, width: side, height: side))
  }

  // Handle top center (12.0, 3.6) has ink.
  let handleAlpha =
    rep.colorAt(x: Int(12.0 * CGFloat(scale)), y: Int(3.6 * CGFloat(scale)))?.alphaComponent ?? 0
  #expect(handleAlpha > 0.9)

  // Solid toolbox body margin at left (4.5, 13.0) has ink.
  let bodyAlpha =
    rep.colorAt(x: Int(4.5 * CGFloat(scale)), y: Int(13.0 * CGFloat(scale)))?.alphaComponent ?? 0
  #expect(bodyAlpha > 0.9)

  // Left notehead center (8.6, 16.5) is punched out cleanly to transparent.
  let leftNoteAlpha =
    rep.colorAt(x: Int(8.6 * CGFloat(scale)), y: Int(16.5 * CGFloat(scale)))?.alphaComponent ?? 1
  #expect(leftNoteAlpha < 0.1)

  // Right notehead center (14.8, 15.5) is punched out cleanly to transparent.
  let rightNoteAlpha =
    rep.colorAt(x: Int(14.8 * CGFloat(scale)), y: Int(15.5 * CGFloat(scale)))?.alphaComponent ?? 1
  #expect(rightNoteAlpha < 0.1)

  // Top-left corner outside the toolbox (1.0, 1.0) is transparent.
  let outsideAlpha =
    rep.colorAt(x: Int(1.0 * CGFloat(scale)), y: Int(1.0 * CGFloat(scale)))?.alphaComponent ?? 1
  #expect(outsideAlpha < 0.1)
}

@MainActor
@Test func quietMenuBarStaysTemplateWithoutDotAndDisablesTemplateWithDot() {
  let quiet = BarLabelDrawing.image(
    for: BarState(count: nil, dot: nil),
    template: BarLabel.template,
    spoken: "Apple Music Toolbox: Healthy")
  #expect(quiet.isTemplate)

  let attention = BarLabelDrawing.image(
    for: BarState(count: "1", dot: .attention),
    template: BarLabel.template,
    spoken: "Apple Music Toolbox: 1 issue")
  #expect(!attention.isTemplate)

  let failed = BarLabelDrawing.image(
    for: BarState(count: "2", dot: .failed),
    template: BarLabel.template,
    spoken: "Apple Music Toolbox: 2 issues")
  #expect(!failed.isTemplate)
}
