"""One foreground confirmation. The caller enforces a deadline and rejects any other response."""
import sys
import AppKit as A


def confirm():
    detail = sys.stdin.read(2401)
    if not detail or len(detail) > 2400 or any(not (32 <= ord(c) <= 126 or c == "\n") for c in detail):
        return
    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    previous = A.NSWorkspace.sharedWorkspace().frontmostApplication()
    alert = A.NSAlert.alloc().init()
    alert.setMessageText_("Icarus • Approve this one action?")
    alert.setInformativeText_("Check the app, destination and details. Cancel anything unexpected. "
                              "Screenshots can include private data.\n\n" + detail)
    cancel = alert.addButtonWithTitle_("Cancel")
    cancel.setKeyEquivalent_("\r")
    alert.addButtonWithTitle_("Approve once").setKeyEquivalent_("")
    app.activateIgnoringOtherApps_(True)
    decision = alert.runModal()
    if previous and app.isActive():
        previous.activateWithOptions_(A.NSApplicationActivateIgnoringOtherApps)
    if decision == A.NSAlertSecondButtonReturn:
        print("APPROVE")


if __name__ == "__main__":
    confirm()
