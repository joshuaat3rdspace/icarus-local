import Foundation
import LocalAuthentication

// No arguments or text from iMessage. Every approval requests fresh local authentication.
let context = LAContext()
context.touchIDAuthenticationAllowableReuseDuration = 0
var error: NSError?
guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else { exit(1) }
if CommandLine.arguments == ["\(CommandLine.arguments[0])", "available"] { exit(0) }
guard CommandLine.arguments.count == 1 else { exit(1) }
context.evaluatePolicy(.deviceOwnerAuthentication,
    localizedReason: "Authorize the single Icarus request reviewed in Terminal") { success, _ in
    exit(success ? 0 : 1)
}
DispatchQueue.main.asyncAfter(deadline: .now() + 75) { context.invalidate(); exit(1) }
dispatchMain()
