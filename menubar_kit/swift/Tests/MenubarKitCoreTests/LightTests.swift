import Testing

@testable import MenubarKitCore

@Test(arguments: [
  (Light.good, "healthy"), (.attention, "needs a look"), (.failed, "failed"),
  (.unknown, "cannot judge"), (.finding, "finding"), (.off, "switched off"),
])
func eachLightHasItsSpokenName(light: Light, name: String) {
  #expect(light.spokenName == name)
}

@Test(arguments: [
  (Light.failed, 0), (.attention, 1), (.unknown, 2), (.finding, 3), (.good, 4), (.off, 4),
])
func eachLightHasItsRank(light: Light, rank: Int) {
  #expect(light.rank == rank)
}

@Test func aFindingRanksBelowEveryProblemAndAboveHealthy() {
  let sorted = [Light.good, .finding, .unknown, .failed, .attention].sorted { $0.rank < $1.rank }
  #expect(sorted == [.failed, .attention, .unknown, .finding, .good])
}
