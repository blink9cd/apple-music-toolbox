import Foundation

/// The words every kit tray's menu shares, so an overflow, a fold, a missing page, and a
/// shortcut read alike in each.
public enum MenuWords {
  /// The trailing text of a page action, and of every row opening that page, while the page
  /// does not exist yet: the action shows disabled with it, never hidden.
  public static let noPageYet = "no page yet"
  /// The mark drawn before an item's Command-key shortcut.
  public static let commandMark = "⌘"

  /// The gray note counting `count` rows the menu cut, which only the page shows, as
  /// "3 more on the page".
  public static func moreOnPage(_ count: Int) -> String {
    "\(count) more on the page"
  }

  /// A fold-out's title for `count` rows folded into it, as "3 more", or with the tray's
  /// `noun` after the count, as "3 more healthy".
  public static func more(_ count: Int, noun: String? = nil) -> String {
    guard let noun else { return "\(count) more" }
    return "\(count) more \(noun)"
  }

  /// A page action's trailing text: none while the page exists, else `noPageYet`.
  public static func pageTrailing(hasPage: Bool) -> String? {
    hasPage ? nil : noPageYet
  }

  /// How an item shows its Command-key shortcut, as a menu does: the mark, then `key`
  /// uppercased; a key with no case, such as ",", shows as it is.
  public static func shortcutLabel(_ key: Character) -> String {
    commandMark + String(key).uppercased()
  }
}
