// The dot's words as a tray outside the kit reaches them: a plain import, not a testable
// one, so this file fails to build if `BarSpeech.words(for:)` stops being public.
// Listensmith speaks them after its song line, without the `<App>:` prefix.
import MenubarKitCore
import Testing

@Test(arguments: [
  (BarDot?.none, "all clear"),
  (.attention, "something needs a look"),
  (.unknown, "something cannot be judged"),
  (.failed, "something failed"),
  (.finding, "something was found"),
  (.waiting, "something is waiting"),
])
func theDotsWordsAreOpenToEveryTray(dot: BarDot?, words: String) {
  #expect(BarSpeech.words(for: dot) == words)
}
