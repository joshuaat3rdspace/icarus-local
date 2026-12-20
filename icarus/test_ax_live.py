"""Opt-in Mac MCP test. Requires Xcode Command Line Tools and a logged-in GUI.
Only the temporary fixture's own button and window ID are used.
"""
import asyncio
import base64
import io
import json
from pathlib import Path
import plistlib
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import AppKit
import ApplicationServices as AX
import Quartz
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image

# The standalone Python interpreter may have no bundle ID. Generate a single-use,
# recognizable bundle with no browser profile, file access or network behavior.
FIXTURE = r"""
#import <Cocoa/Cocoa.h>
@interface Fixture : NSObject
@property (strong) NSWindow *window;
@end
@implementation Fixture
- (void)verify:(NSButton *)sender {
    sender.title = @"Verified";
    self.window.backgroundColor = [NSColor colorWithSRGBRed:0.06 green:0.8 blue:0.25 alpha:1];
    [self.window display];
}
@end

int main(void) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        Fixture *delegate = [Fixture new];
        NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,340,200)
            styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
        delegate.window = window;
        window.title = @"Icarus temporary control test";
        window.backgroundColor = [NSColor colorWithSRGBRed:0.9 green:0.1 blue:0.08 alpha:1];
        NSButton *button = [NSButton buttonWithTitle:@"Verify fixture" target:delegate action:@selector(verify:)];
        button.frame = NSMakeRect(60,20,220,36);
        [window.contentView addSubview:button];
        [window center];
        [window makeKeyAndOrderFront:nil];
        [app activateIgnoringOtherApps:YES];
        printf("%ld\n", (long)window.windowNumber);
        fflush(stdout);
        [NSTimer scheduledTimerWithTimeInterval:53 repeats:NO block:^(NSTimer *timer) {
            [delegate.window orderOut:nil];
            [app terminate:nil];
        }];
        [app run];
    }
    return 0;
}
"""


def build_fixture(directory, target):
    contents = Path(directory) / "IcarusFixture.app/Contents"
    binary = contents / "MacOS/IcarusFixture"
    binary.parent.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps(dict(
        CFBundleExecutable=binary.name, CFBundleIdentifier=target, CFBundleName="IcarusFixture",
        CFBundlePackageType="APPL", CFBundleVersion="1", NSHighResolutionCapable=True)))
    subprocess.run(["/usr/bin/xcode-select", "-p"], check=True, stdout=subprocess.DEVNULL, timeout=5)
    subprocess.run(["/usr/bin/clang", "-x", "objective-c", "-fobjc-arc", "-fblocks",
                    "-Wno-deprecated-declarations", "-framework", "Cocoa", "-", "-o", str(binary)],
                   input=FIXTURE, text=True, check=True, timeout=60)
    return binary


async def exercise(session, child, target):
    window_id = int(await asyncio.wait_for(child.stdout.readline(), 8))
    if window_id <= 0:
        raise RuntimeError("No fixture window")

    def focused():
        AppKit.NSRunLoop.currentRunLoop().runUntilDate_(
            AppKit.NSDate.dateWithTimeIntervalSinceNow_(0.01))
        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return (child.returncode is None and front and front.processIdentifier() == child.pid
                and front.bundleIdentifier() == target)

    deadline = time.monotonic() + 5
    while not focused():
        if child.returncode is not None or time.monotonic() >= deadline:
            raise RuntimeError("Fixture did not gain focus. No interaction attempted.")
        await asyncio.sleep(0.05)

    async def call(tool, **args):
        if not focused():
            raise RuntimeError("Fixture lost focus. Stopping test.")
        result = await session.call_tool(tool, args)
        if result.isError:
            raise RuntimeError(f"{tool} failed on fixture. {result.content[0].text[:200]}")
        return result

    async def snapshot():
        result = await call("mac_snapshot", target=target)
        return result.structuredContent or json.loads(result.content[0].text)

    async def verify_green():
        for _ in range(4):
            result = await call("mac_screenshot", window_id=window_id, max_edge=640)
            data = json.loads(next(i.text for i in result.content if i.type == "text"))
            if data["pid"] != child.pid or data["window_id"] != window_id:
                raise AssertionError("Unexpected capture identity")
            image, = [i for i in result.content if i.type == "image"]
            with Image.open(io.BytesIO(base64.b64decode(image.data, validate=True))) as frame:
                if frame.format != "PNG" or frame.size != (data["image_width"], data["image_height"]):
                    raise AssertionError("Invalid fixture PNG")
                r, g, b = frame.convert("RGB").getpixel((frame.width // 2, frame.height // 2))
                if g > 140 and g - max(r, b) > 60:
                    return
            await asyncio.sleep(0.1)
        raise AssertionError("Fixture screenshot did not show expected color")

    # Allow WindowServer to publish the newly activated fixture.
    for _ in range(12):
        result = await call("mac_windows", target=target)
        windows = (result.structuredContent or json.loads(result.content[0].text))["windows"]
        if any(w["window_id"] == window_id and w["pid"] == child.pid for w in windows):
            break
        await asyncio.sleep(0.1)
    else:
        raise RuntimeError("Fixture window identity mismatch")
    view = await snapshot()
    button, = [e for e in view["elements"] if e["role"] == "AXButton"
               and e["label"] == "Verify fixture" and "press" in e.get("actions", [])]
    await call("mac_action", target=target, snapshot_id=view["snapshot_id"],
               index=button["index"], action="press")
    for _ in range(6):
        if any(e["label"] == "Verified" for e in (await snapshot())["elements"]):
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError("Button title did not update")
    await verify_green()


async def main():
    if not (AX.AXIsProcessTrusted() and Quartz.CGPreflightPostEventAccess()
            and Quartz.CGPreflightScreenCaptureAccess()):
        raise PermissionError("Accessibility and Screen Recording required for this optional test")
    target = "org.icarus.fixture.t" + secrets.token_hex(8)
    server = StdioServerParameters(command=sys.executable,
                                   args=["-IB", str(Path(__file__).with_name("mac_mcp.py").resolve())])
    with TemporaryDirectory() as directory:
        binary = build_fixture(directory, target)
        async with stdio_client(server) as streams, ClientSession(*streams) as session:
            await session.initialize()
            child = await asyncio.create_subprocess_exec(str(binary), stdout=asyncio.subprocess.PIPE)
            try:
                await asyncio.wait_for(exercise(session, child, target), timeout=48)
            finally:
                if child.returncode is None:
                    child.terminate()
                await child.wait()
    print("PASS  Native Mac MCP found and pressed a fixture button and verified a window-only PNG.")


if __name__ == "__main__":
    asyncio.run(main())
