import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import build


class BuildTest(unittest.TestCase):
    def test_package_layout_and_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            out = build.build("https://example.test/mcp", "ref-123", Path(d) / "p.zip")
            with zipfile.ZipFile(out) as z:
                names = set(z.namelist())
                self.assertTrue({"manifest.json", "color.png", "outline.png",
                                 "skills/feature-request-handoff/SKILL.md"} <= names)
                data = json.loads(z.read("manifest.json"))
                self.assertTrue(z.read("color.png").startswith(b"\x89PNG"))
        remote = data["agentConnectors"][0]["toolSource"]["remoteMcpServer"]
        self.assertEqual(remote["mcpServerUrl"], "https://example.test/mcp")
        self.assertEqual(remote["authorization"], {"type": "OAuthPluginVault", "referenceId": "ref-123"})
        self.assertEqual(data["version"], build.VERSION)
        self.assertNotIn("$", json.dumps(data).replace("$schema", ""))

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            build.manifest("http://example.test/mcp", "ref")
        with self.assertRaises(ValueError):
            build.manifest("https://example.test/mcp", " ")

    def test_skill_rules(self):
        self.assertEqual(build.skill_errors(build.HERE / "skills" / "feature-request-handoff"), [])
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "My_Skill"
            bad.mkdir()
            (bad / "SKILL.md").write_text("---\nname: other\ndescription: x\n---\nbody\n")
            self.assertTrue(build.skill_errors(bad))


if __name__ == "__main__":
    unittest.main()
