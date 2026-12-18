// Native AppKit/CoreGraphics drawing for the Solid + Cut-out Note toolbox mark: a 16x16
// monochrome template glyph for the menu bar using a transparency layer with `.clear` blend
// mode so the beamed eighth note cuts cleanly through the toolbox silhouette.
//
// Excluded from coverage as a real-host seam: AppKit drawing only; geometry lives in
// ToolboxCore's `ToolboxMark` and pixels are checked by `ToolboxLiveSmokeTests`.
import AppKit
import CoreGraphics
import ToolboxCore

/// Draws the toolbox mark natively as a 16x16 monochrome template image for `BarLabelImage`.
public enum BarLabel {
  /// Menu-bar glyph side length in points.
  public static let side: CGFloat = 16

  /// Draw the Solid + Cut-out Note mark onto `context`, scaled from `ToolboxMark.grid` into
  /// `rect`, punching out the beamed eighth note inside a transparency layer.
  public static func drawMark(in context: CGContext, rect: CGRect, color: CGColor) {
    context.saveGState()
    let scaleX = rect.width / ToolboxMark.grid
    let scaleY = rect.height / ToolboxMark.grid
    context.translateBy(x: rect.minX, y: rect.minY)
    context.scaleBy(x: scaleX, y: scaleY)

    context.beginTransparencyLayer(auxiliaryInfo: nil)

    context.setStrokeColor(color)
    context.setLineWidth(ToolboxMark.handleLineWidth)
    context.setLineCap(.round)
    context.addPath(ToolboxMark.handlePath())
    context.strokePath()

    context.setFillColor(color)
    context.addPath(ToolboxMark.bodyPath())
    context.fillPath()

    context.setBlendMode(.clear)
    for cutout in ToolboxMark.noteCutoutPaths() {
      context.addPath(cutout)
      context.fillPath()
    }
    context.setBlendMode(.normal)

    context.endTransparencyLayer()
    context.restoreGState()
  }

  /// Monochrome 16x16 template glyph for `BarLabelImage`, tinted automatically by the menu bar.
  @Sendable public static func template() -> NSImage {
    let image = NSImage(size: NSSize(width: side, height: side), flipped: true) { rect in
      guard let context = NSGraphicsContext.current?.cgContext else { return false }
      drawMark(in: context, rect: rect, color: NSColor.black.cgColor)
      return true
    }
    image.isTemplate = true
    image.accessibilityDescription = ToolboxSettings.displayName
    return image
  }
}
