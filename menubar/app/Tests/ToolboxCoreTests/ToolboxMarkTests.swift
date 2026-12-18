import CoreGraphics
import Testing
import ToolboxCore

@Test func handleBodyAndNoteCutoutFitWithinGrid() {
  let bounds = CGRect(x: 0, y: 0, width: ToolboxMark.grid, height: ToolboxMark.grid)

  let handle = ToolboxMark.handlePath()
  #expect(!handle.isEmpty)
  #expect(bounds.contains(handle.boundingBoxOfPath))
  #expect(handle.boundingBoxOfPath.minY < ToolboxMark.bodyRect.minY)

  let body = ToolboxMark.bodyPath()
  #expect(!body.isEmpty)
  #expect(body.boundingBoxOfPath == ToolboxMark.bodyRect)
  #expect(bounds.contains(body.boundingBoxOfPath))

  let cutouts = ToolboxMark.noteCutoutPaths()
  #expect(cutouts.count == 5)
  for cutout in cutouts {
    #expect(!cutout.isEmpty)
    #expect(ToolboxMark.bodyRect.contains(cutout.boundingBoxOfPath))
  }
}
