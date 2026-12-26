// The dot's words as a tray outside the kit reaches them: a plain import, not a testable
// one, so this file fails to build if `BarSpeech.words(for:)` stops being public.
// Listensmith speaks them after its song line, without the `<App>:` prefix.
import MenubarKitCore
import Testing

@Test(arguments: [
  (BarDot?.none, "all clear"),
  (.attention, "alert"),
  (.unknown, "status unknown"),
  (.failed, "failed"),
  (.finding, "to triage"),
  (.waiting, "waiting"),
])
func theDotsWordsAreOpenToEveryTray(dot: BarDot?, words: String) {
  #expect(BarSpeech.words(for: dot) == words)
}
