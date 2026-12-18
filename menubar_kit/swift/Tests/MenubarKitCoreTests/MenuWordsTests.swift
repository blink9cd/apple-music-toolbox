import Testing

@testable import MenubarKitCore

@Test(arguments: [(1, "1 more on the page"), (3, "3 more on the page")])
func theOverflowNoteCountsWhatOnlyThePageShows(count: Int, text: String) {
  #expect(MenuWords.moreOnPage(count) == text)
}

@Test func aFoldWithNoNounReadsAsACountAlone() {
  #expect(MenuWords.more(3) == "3 more")
  #expect(MenuWords.more(3, noun: nil) == "3 more")
}

@Test func aFoldWithANounNamesWhatItHolds() {
  #expect(MenuWords.more(3, noun: "healthy") == "3 more healthy")
}

@Test func aMissingPageReadsNoPageYet() {
  #expect(MenuWords.noPageYet == "no page yet")
  #expect(MenuWords.pageTrailing(hasPage: false) == "no page yet")
}

@Test func aPageThatExistsTakesNoTrailingWord() {
  #expect(MenuWords.pageTrailing(hasPage: true) == nil)
}

@Test(arguments: [(Character("q"), "⌘Q"), (",", "⌘,"), ("R", "⌘R")])
func aShortcutReadsAsTheCommandMarkAndItsKey(key: Character, label: String) {
  #expect(MenuWords.shortcutLabel(key) == label)
}
