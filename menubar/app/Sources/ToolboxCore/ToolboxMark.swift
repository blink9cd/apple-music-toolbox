import CoreGraphics

/// Pure geometry for the Solid + Cut-out Note toolbox mark on a 24x24 grid with y running
/// downward: a stroked arched handle atop a filled rounded toolbox body with a beamed eighth
/// note punched out cleanly.
public enum ToolboxMark {
  /// Side length of the design grid.
  public static let grid: CGFloat = 24
  /// Stroke width of the arched toolbox handle on the 24-unit grid.
  public static let handleLineWidth: CGFloat = 1.8
  /// Rounded rectangle bounds of the solid toolbox body.
  public static let bodyRect = CGRect(x: 2.5, y: 7.0, width: 19.0, height: 13.4)
  /// Corner radius of the toolbox body.
  public static let bodyCornerRadius: CGFloat = 2.6

  /// Stroked arched handle path:
  /// `M 8.5 7.2 V 5.2 Q 8.5 3.6 10.1 3.6 H 13.9 Q 15.5 3.6 15.5 5.2 V 7.2`.
  public static func handlePath() -> CGPath {
    let path = CGMutablePath()
    path.move(to: CGPoint(x: 8.5, y: 7.2))
    path.addLine(to: CGPoint(x: 8.5, y: 5.2))
    path.addQuadCurve(to: CGPoint(x: 10.1, y: 3.6), control: CGPoint(x: 8.5, y: 3.6))
    path.addLine(to: CGPoint(x: 13.9, y: 3.6))
    path.addQuadCurve(to: CGPoint(x: 15.5, y: 5.2), control: CGPoint(x: 15.5, y: 3.6))
    path.addLine(to: CGPoint(x: 15.5, y: 7.2))
    return path
  }

  /// Filled rounded rectangle path for the toolbox body.
  public static func bodyPath() -> CGPath {
    CGPath(
      roundedRect: bodyRect,
      cornerWidth: bodyCornerRadius,
      cornerHeight: bodyCornerRadius,
      transform: nil)
  }

  /// Cut-out shapes forming the beamed eighth note: tilted beam, two vertical stems, and two
  /// rotated notehead ellipses.
  public static func noteCutoutPaths() -> [CGPath] {
    let beam = CGMutablePath()
    beam.move(to: CGPoint(x: 9.2, y: 10.0))
    beam.addLine(to: CGPoint(x: 16.7, y: 8.9))
    beam.addLine(to: CGPoint(x: 16.7, y: 10.7))
    beam.addLine(to: CGPoint(x: 9.2, y: 11.8))
    beam.closeSubpath()

    let leftStem = CGPath(rect: CGRect(x: 9.2, y: 10.0, width: 1.3, height: 6.3), transform: nil)
    let rightStem = CGPath(rect: CGRect(x: 15.4, y: 9.0, width: 1.3, height: 6.3), transform: nil)

    let leftNotehead = rotatedEllipse(
      center: CGPoint(x: 8.6, y: 16.5), radiusX: 1.9, radiusY: 1.4, degrees: -20)
    let rightNotehead = rotatedEllipse(
      center: CGPoint(x: 14.8, y: 15.5), radiusX: 1.9, radiusY: 1.4, degrees: -20)

    return [beam, leftStem, rightStem, leftNotehead, rightNotehead]
  }

  /// Build an ellipse centered at `center` with radii `(radiusX, radiusY)`, rotated by `degrees`.
  private static func rotatedEllipse(
    center: CGPoint, radiusX: CGFloat, radiusY: CGFloat, degrees: CGFloat
  ) -> CGPath {
    let radians = degrees * .pi / 180
    var transform = CGAffineTransform(translationX: center.x, y: center.y)
      .rotated(by: radians)
    let localRect = CGRect(
      x: -radiusX, y: -radiusY, width: radiusX * 2, height: radiusY * 2)
    return CGPath(ellipseIn: localRect, transform: &transform)
  }
}
