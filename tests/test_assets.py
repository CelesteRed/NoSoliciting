import re
import unittest
from pathlib import Path

from nosoliciting.targets import all_targets

ROOT = Path(__file__).resolve().parent.parent


class AssetTests(unittest.TestCase):
    def test_every_app_has_icons_at_every_scale(self):
        sizes = re.search(r"ICON_SIZES = \(([^)]*)\)", (ROOT / "nosoliciting" / "ui.py").read_text()).group(1)
        for t in all_targets():
            for size in (int(x) for x in sizes.split(",")):
                png = ROOT / "assets" / "apps" / f"{t.key}-{size}.png"
                self.assertTrue(png.is_file(), png)
                self.assertEqual(png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_suggest_button_points_at_an_existing_issue_form(self):
        template = re.search(r"template=([\w.-]+)", (ROOT / "nosoliciting" / "ui.py").read_text()).group(1)
        self.assertTrue((ROOT / ".github" / "ISSUE_TEMPLATE" / template).is_file(), template)

    def test_issue_forms_are_valid(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("pyyaml not installed")
        for form in (ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml"):
            data = yaml.safe_load(form.read_text())
            if form.name == "config.yml":
                continue
            self.assertTrue(data["name"] and data["description"], form)
            ids = [b["id"] for b in data["body"] if b["type"] != "markdown"]
            self.assertEqual(len(ids), len(set(ids)), f"{form}: duplicate ids")
            for b in data["body"]:
                self.assertIn(b["type"], {"markdown", "input", "textarea", "dropdown", "checkboxes"}, form)
                if b["type"] in ("dropdown", "checkboxes"):
                    self.assertTrue(b["attributes"]["options"], form)


if __name__ == "__main__":
    unittest.main()
