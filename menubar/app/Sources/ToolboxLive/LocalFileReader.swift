// Reads one small regular file without following symlinks and under an explicit byte cap.
//
// Excluded from coverage as a real-host seam: POSIX open/fstat/read wrapper.
import Foundation
import ToolboxCore

/// Reads one small regular file without following symlinks and under an explicit byte cap.
enum LocalFileReader {
  static let notRegularFile = "not a regular file"
  private static let chunkSize = 64 * 1024

  static func read(_ path: String, limit: Int) -> FileRead {
    let descriptor = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW)
    guard descriptor >= 0 else {
      return errno == ENOENT ? .missing : .failed(reason(errno))
    }
    defer { close(descriptor) }
    var info = stat()
    guard fstat(descriptor, &info) == 0 else { return .failed(reason(errno)) }
    guard info.st_mode & S_IFMT == S_IFREG else { return .failed(notRegularFile) }
    guard info.st_size <= limit else { return .tooLarge }
    return readAll(descriptor, limit: limit)
  }

  private static func readAll(_ descriptor: Int32, limit: Int) -> FileRead {
    var kept = Data()
    var buffer = [UInt8](repeating: 0, count: chunkSize)
    while true {
      let count = Darwin.read(descriptor, &buffer, buffer.count)
      if count < 0, errno == EINTR { continue }
      guard count >= 0 else { return .failed(reason(errno)) }
      guard count > 0 else { return .data(kept) }
      kept.append(contentsOf: buffer[0..<count])
      if kept.count > limit { return .tooLarge }
    }
  }

  private static func reason(_ code: Int32) -> String {
    String(cString: strerror(code))
  }
}
