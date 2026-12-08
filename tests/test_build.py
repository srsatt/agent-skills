import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copytree(REPO / "src", self.root / "src")
        shutil.copy2(REPO / "build.py", self.root / "build.py")
        shutil.copy2(REPO / ".gitignore", self.root / ".gitignore")
        shutil.copytree(REPO / ".githooks", self.root / ".githooks")

    def build(self, *args):
        return subprocess.run(
            [sys.executable, str(self.root / "build.py"), *args],
            cwd=self.root, text=True, capture_output=True,
        )

    def test_build_preserves_skills_and_locks_meta_dependencies(self):
        standalone = self.root / "src/standalone-pins.pkl"
        standalone.write_text(standalone.read_text().replace('  "fallow-review"\n', ""))
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        original = REPO / "skills/meta-ui/SKILL.md"
        self.assertEqual((self.root / "skills/meta-ui/SKILL.md").read_bytes(), original.read_bytes())
        self.assertEqual((self.root / "skills/ui-design-foundations/SKILL.md").read_bytes(),
                         (self.root / "src/skills/ui-design-foundations/SKILL.md").read_bytes())
        lock = json.loads((self.root / "skills-lock.json").read_text())
        pins = json.loads((self.root / "src/skill-pins.json").read_text())
        self.assertEqual(lock["skills"]["fallow-review"], pins["skills"]["fallow-review"])
        self.assertEqual(self.build("--check").returncode, 0)
        before = (self.root / "skills-lock.json").read_bytes()
        self.assertEqual(self.build().returncode, 0)
        self.assertEqual((self.root / "skills-lock.json").read_bytes(), before)

    def test_undeclared_references_fail_without_changing_output(self):
        self.assertEqual(self.build().returncode, 0)
        output = self.root / "skills/meta-ui/SKILL.md"
        before = output.read_bytes()
        source = self.root / "src/meta-skills/meta-ui.pkl"
        source.write_text(source.read_text().replace("## Workflow", "## Workflow\nUse `$missing-skill`."))
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing-skill", result.stderr)
        self.assertEqual(output.read_bytes(), before)

    def test_invalid_description_fails_without_changing_output(self):
        self.assertEqual(self.build().returncode, 0)
        source = self.root / "src/meta-skills/meta-verify.pkl"
        text = source.read_text()
        description = next(line for line in text.splitlines() if line.startswith("description: "))
        source.write_text(text.replace(description, "description: invalid: description"))
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Description must be a quoted YAML string: meta-verify", result.stderr)

    def test_adding_a_locked_meta_dependency_updates_the_lock(self):
        standalone = self.root / "src/standalone-pins.pkl"
        standalone.write_text(standalone.read_text().replace('  "caveman"\n', ""))
        self.assertEqual(self.build().returncode, 0)
        lock_path = self.root / "skills-lock.json"
        self.assertNotIn("caveman", json.loads(lock_path.read_text())["skills"])
        source = self.root / "src/meta-skills/meta-ui.pkl"
        text = source.read_text().replace("## Workflow", "## Workflow\nUse `$caveman` if needed.")
        text = text.replace("dependencies {", 'dependencies {\n  ["caveman"] = new { required = false; source = "locked" }')
        source.write_text(text)
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        pins = json.loads((self.root / "src/skill-pins.json").read_text())
        self.assertEqual(json.loads(lock_path.read_text())["skills"]["caveman"], pins["skills"]["caveman"])

    def test_missing_pin_fails_without_changing_lock(self):
        self.assertEqual(self.build().returncode, 0)
        output = self.root / "skills-lock.json"
        before = output.read_bytes()
        pins_path = self.root / "src/skill-pins.json"
        pins = json.loads(pins_path.read_text())
        del pins["skills"]["modern-web-guidance"]
        pins_path.write_text(json.dumps(pins))
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("modern-web-guidance", result.stderr)
        self.assertEqual(output.read_bytes(), before)

    def test_build_refuses_to_overwrite_an_edited_lock(self):
        self.assertEqual(self.build().returncode, 0)
        output = self.root / "skills-lock.json"
        lock = json.loads(output.read_text())
        lock["skills"]["caveman"]["computedHash"] = "edited"
        output.write_text(json.dumps(lock))
        before = output.read_bytes()
        source = self.root / "src/meta-skills/meta-ui.pkl"
        source.write_text(source.read_text().replace("## Workflow", "## Workflow\nCheck it."))
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("edited skills-lock.json", result.stderr)
        self.assertEqual(output.read_bytes(), before)

    def test_build_refuses_to_recreate_a_removed_generated_file(self):
        self.assertEqual(self.build().returncode, 0)
        output = self.root / "skills/meta-ui/SKILL.md"
        output.unlink()
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Refusing to recreate removed generated file", result.stderr)
        self.assertFalse(output.exists())

    def test_pre_commit_builds_staged_sources_and_preserves_edited_outputs(self):
        self.assertEqual(self.build().returncode, 0)
        (self.root / "tests").mkdir()
        (self.root / "tests/test_build.py").write_text(
            "import unittest\nfrom pathlib import Path\nclass Fixture(unittest.TestCase):\n"
            "    def test_output(self): self.assertTrue(Path('skills/meta-ui/SKILL.md').is_file())\n"
        )
        clean_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        def git(*args):
            return subprocess.run(["git", *args], cwd=self.root, env=clean_env, text=True, capture_output=True)
        for args in (("init", "-q"), ("config", "user.name", "Skill Test"),
                     ("config", "user.email", "skill-test@example.invalid"),
                     ("add", "-A"), ("commit", "-qm", "Initial skill sources"),
                     ("config", "core.hooksPath", ".githooks")):
            result = git(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
        source = self.root / "src/meta-skills/meta-ui.pkl"
        source.write_text(source.read_text().replace("## Workflow", "## Workflow\nCheck the build output."))
        self.assertEqual(git("add", str(source)).returncode, 0)
        result = git("commit", "-qm", "Update workflow")
        self.assertEqual(result.returncode, 0, result.stderr)
        generated = self.root / "skills/meta-ui/SKILL.md"
        self.assertIn("Check the build output.", generated.read_text())
        self.assertEqual(git("status", "--porcelain").stdout.strip(), "")
        generated.write_text(generated.read_text() + "Manual edit.\n")
        source.write_text(source.read_text().replace("Check the build output.", "Check it again."))
        self.assertEqual(git("add", str(source)).returncode, 0)
        result = git("commit", "-qm", "Update again")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Manual edit.", generated.read_text())

    def test_git_hook_environment_cannot_change_another_repository(self):
        sentinel = self.root / "sentinel"
        sentinel.mkdir()
        clean_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        init = subprocess.run(["git", "init", "-q", str(sentinel)], env=clean_env, capture_output=True, text=True)
        self.assertEqual(init.returncode, 0, init.stderr)
        config = sentinel / ".git/config"
        before = config.read_bytes()
        hook_env = dict(clean_env, GIT_DIR=str(sentinel / ".git"), GIT_WORK_TREE=str(sentinel))
        result = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "test_build.BuildTest.test_pre_commit_builds_staged_sources_and_preserves_edited_outputs"],
            cwd=REPO / "tests", env=hook_env, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(config.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
