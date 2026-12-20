"""Synthetic Accessibility graph. No interaction with applications or user data."""
import unittest
from unittest.mock import patch

if __package__:
    from . import mac_ax as ax
else:
    import mac_ax as ax

TARGET = "com.google.Chrome"


class AccessibilityTests(unittest.TestCase):
    def setUp(self):
        self.api = self.enterContext(patch.object(ax, "AX"))
        kit = self.enterContext(patch.object(ax, "AppKit"))
        self.enterContext(patch.object(ax, "_last", None))
        self.front = kit.NSWorkspace.sharedWorkspace().frontmostApplication.return_value
        self.front.bundleIdentifier.return_value = TARGET
        self.front.processIdentifier.return_value = 77
        self.api.AXIsProcessTrusted.return_value = True
        self.api.AXUIElementCreateApplication.return_value = "app"
        self.api.AXUIElementPerformAction.return_value = 0
        self.api.AXUIElementSetAttributeValue.return_value = 0
        self.api.AXUIElementCopyAttributeValue.side_effect = self.read
        self.api.AXUIElementCopyAttributeValues.side_effect = self.children
        self.api.AXUIElementCopyActionNames.side_effect = lambda n, _: (0, self.nodes[n].get("actions", []))
        self.api.AXUIElementIsAttributeSettable.side_effect = lambda n, k, _: (0, n == "field")
        self.nodes = {
            "app": dict(AXFocusedWindow="window", AXFocusedUIElement="field", AXMenuBar="menu"),
            "window": dict(AXRole="AXWindow", AXTitle="Example", AXChildren=["tab", "page"]),
            "menu": dict(AXRole="AXMenuBar", AXChildren=["menuitem"]),
            "menuitem": dict(AXRole="AXMenuBarItem", AXTitle="File", actions=["AXShowMenu"]),
            "tab": dict(AXRole="AXRadioButton", AXTitle="First tab", AXValue=1, actions=["AXPress"]),
            "page": dict(AXRole="AXWebArea", AXURL="https://example.org/a?query=hidden-value",
                         AXChildren=["heading", "field", "submit", "disabled", "radio"]),
            "heading": dict(AXRole="AXHeading", AXValue="Hello"),
            "field": dict(AXRole="AXTextField", AXFocused=True, AXDescription="Name"),
            "submit": dict(AXRole="AXButton", AXTitle="Submit", AXWindow="window", actions=["AXPress"]),
            "disabled": dict(AXRole="AXButton", AXTitle="Submit more", AXEnabled=False, actions=["AXPress"]),
            "radio": dict(AXRole="AXRadioButton", AXTitle="Page radio", AXValue=0),
        }
        self.reads = set()

    def read(self, node, attr, out):
        self.reads.add((node, attr))
        return 0, self.nodes[node].get(attr)

    def children(self, node, attr, start, count, out):
        return 0, self.nodes[node].get(attr, [])[start:start+count]

    def submit(self):
        view = ax.snapshot(TARGET, scope="page", contains="Submit")
        return TARGET, view["snapshot_id"], view["elements"][0]["index"], "press"

    def test_filters_and_pagination(self):
        tabs = ax.snapshot(TARGET, scope="tabs")["elements"]
        self.assertEqual([e["label"] for e in tabs], ["First tab"])
        self.assertTrue(tabs[0]["selected"])
        self.assertNotIn(("heading", "AXValue"), self.reads)
        view = ax.snapshot(TARGET, scope="page", contains="suBmIT", limit=1)
        self.assertEqual(view["elements"][0]["label"], "Submit")
        self.assertTrue(view["truncated"])
        rest = ax.snapshot(TARGET, scope="page", contains="submit", offset=view["next_offset"])
        self.assertEqual(rest["elements"], [dict(index=1, role="AXButton", label="Submit more", disabled=True)])
        self.assertRaises(RuntimeError, ax.act, TARGET, rest["snapshot_id"], 1, "press")
        menu = ax.snapshot(TARGET, scope="menu", contains="File")["elements"]
        self.assertEqual(menu[0]["actions"], ["menu"])

    def test_protected_and_editable_values_never_requested(self):
        fields = {
            "secure": dict(AXRole="AXTextField", AXSubrole="AXSecureTextField"),
            "masked": dict(AXRole="AXSecureTextField"),
            "pin": dict(AXRole="AXTextField", AXTitle="Verification code"),
            "protected": dict(AXRole="AXStaticText", AXProtectedContent=True),
        }
        for name, row in fields.items():
            self.nodes[name] = dict(row, AXChildren=["forbidden-child"], actions=["AXPress"])
            self.nodes["page"]["AXChildren"].append(name)
        for role in ("AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"):
            self.nodes["field"]["AXRole"] = role
            view = ax.snapshot(TARGET, scope="page")
            protected = [e for e in view["elements"] if e["label"] == "protected"]
            self.assertEqual(len(protected), len(fields))
            self.assertFalse(any("actions" in item for item in protected))
            self.assertNotIn(("field", "AXValue"), self.reads)
        for key in fields:
            self.assertNotIn((key, "AXValue"), self.reads)
            self.nodes["app"]["AXFocusedUIElement"] = key
            self.assertRaises(PermissionError, ax.check_field, TARGET)
        self.nodes["app"]["AXFocusedUIElement"] = None
        self.assertRaises(PermissionError, ax.check_field, TARGET)

    def test_text_and_url_redaction(self):
        self.nodes["heading"]["AXValue"] = "Hello https://example.org/show?a=private-value token=sample-data"
        view = ax.snapshot(TARGET, scope="page")
        self.assertEqual(view["elements"][0]["origin"], "https://example.org")
        self.assertIn("Hello https://example.org [hidden]", str(view))
        for marker in ("hidden-value", "private-value", "sample-data"):
            self.assertNotIn(marker, str(view))

    def test_missing_roles_and_protected_ancestors_block_input(self):
        for role in (None, "", "AXUnknown"):
            with patch.dict(self.nodes["field"], {"AXRole": role}):
                self.assertRaises(PermissionError, ax.check_field, TARGET)
        self.nodes["field"]["AXParent"] = "container"
        self.nodes["container"] = dict(AXRole="AXGroup", AXProtectedContent=True)
        self.assertRaises(PermissionError, ax.check_field, TARGET)
        self.assertNotIn(("field", "AXValue"), self.reads)
        self.assertNotIn(("container", "AXValue"), self.reads)

    def test_sensitive_description_overrides_innocuous_title(self):
        self.nodes["submit"]["AXDescription"] = "Show password"
        self.nodes["app"]["AXFocusedUIElement"] = "submit"
        view = ax.snapshot(TARGET, scope="focused")
        self.assertEqual(view["elements"], [dict(index=1, role="AXButton", label="protected")])
        self.assertRaises(PermissionError, ax.check_field, TARGET)
        self.assertRaises(RuntimeError, ax.act, TARGET, view["snapshot_id"], 1, "press")
        self.api.AXUIElementPerformAction.assert_not_called()

    def test_ordinary_document_shortcut_focus(self):
        self.nodes["app"]["AXFocusedUIElement"] = "page"
        self.nodes["page"]["AXParent"] = "window"
        for role in ["AXWebArea", "AXDocument"]:
            self.nodes["page"]["AXRole"] = role
            self.assertEqual(ax.check_field(TARGET)[1], "page")

    def test_press_and_focus_are_single_use(self):
        control = self.submit()
        ax.act(*control)
        self.api.AXUIElementPerformAction.assert_called_once_with("submit", "AXPress")
        self.assertRaises(RuntimeError, ax.act, *control)
        view = ax.snapshot(TARGET, scope="focused")
        self.assertTrue(view["elements"][0]["focused"])
        ax.act(TARGET, view["snapshot_id"], 1, "focus")
        self.api.AXUIElementSetAttributeValue.assert_called_once_with("field", "AXFocused", True)

    def test_changes_after_snapshot_prevent_actions(self):
        for node, key, value in [
            ("window", "AXTitle", "Changed"), ("window", "AXDocument", "Different"),
            ("page", "AXURL", "https://example.org/other"), ("submit", "AXWindow", "other"),
            ("submit", "AXTitle", "Changed"), ("submit", "AXProtectedContent", True),
            ("submit", "AXEnabled", False), ("submit", "actions", []),
        ]:
            control = self.submit()
            with self.subTest(key=key), patch.dict(self.nodes[node], {key: value}):
                self.assertRaises((RuntimeError, ValueError), ax.act, *control)
        control = self.submit()
        self.front.processIdentifier.return_value = 78
        self.assertRaises(RuntimeError, ax.act, *control)
        self.api.AXUIElementPerformAction.assert_not_called()

    def test_expiry_and_superseded_view(self):
        control = self.submit()
        other = self.submit()
        self.assertRaises(RuntimeError, ax.act, *control)
        self.assertRaises(RuntimeError, ax.act, *other)
        control = self.submit()
        with patch.object(ax.time, "monotonic", return_value=ax._last.created + 121):
            self.assertRaises(RuntimeError, ax.act, *control)
        self.api.AXUIElementPerformAction.assert_not_called()

    def test_permission_and_focus_guards(self):
        for target in ["com.apple.Passwords", "com.apple.Terminal", "com.apple.SecurityAgent"]:
            self.assertRaises(PermissionError, ax.snapshot, target)
        self.api.AXIsProcessTrusted.return_value = False
        self.assertRaises(PermissionError, ax.snapshot, TARGET)
        self.api.AXIsProcessTrusted.return_value = True
        self.front.bundleIdentifier.return_value = "org.other.App"
        self.assertRaises(RuntimeError, ax.snapshot, TARGET)
        self.api.AXUIElementCreateApplication.assert_not_called()
        self.front.bundleIdentifier.side_effect = [TARGET, "org.other.App"]
        self.assertRaises(RuntimeError, ax.snapshot, TARGET)
        self.assertIsNone(ax._last)

    def test_input_limits(self):
        for data in [dict(contains="x"*101), dict(scope="other"), dict(limit=0),
                     dict(limit=101), dict(offset=-1), dict(offset=2001)]:
            self.assertRaises(ValueError, ax.snapshot, TARGET, **data)
        self.api.AXUIElementCreateApplication.assert_not_called()


if __name__ == "__main__":
    unittest.main()
