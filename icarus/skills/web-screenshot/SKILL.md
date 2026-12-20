---
name: web-screenshot
description: Capture reproducible page screenshots at requested sizes and confirm the intended content is visible.
---

# Capture a web page

Confirm the target page, requested state, viewport dimensions, scale and whether the output should show the viewport or full page. Obtain approval for browser access and local capture. Use only approved pages and avoid unrelated windows.

1. Prefer a local page or a dedicated browser context. Check for private content, account identifiers, notifications and sensitive URL parameters before capture. If these cannot be excluded safely, stop and request a sanitized example.
2. Set the requested viewport if the available browser supports it. Wait for the relevant content, fonts and images to settle. Record any unresolved loading state or blocked asset.
3. Capture each requested view to a distinct approved local artifact. Preserve prior evidence. Record the viewport, image dimensions, device scale if available and any scroll position needed to reproduce the state.
4. Reopen the saved image when possible. Confirm it decodes, contains the expected region and shows no unexpected overlay, blank content, clipping or private details.
5. For a comparison, match viewport, scale, content and interaction state across captures. Note any remaining differences in conditions.

For example, a full-page image may show a menu below the fold. Pair it with a viewport capture when the question is whether visitors can see the menu immediately.

If capture is unavailable offline, return a precise capture plan or inspect supplied images. Report the difference between an image saved and an image visually checked. Never upload or send captures.
