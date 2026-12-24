"""Plays through saving history.csv with real git, in throwaway folders on this machine."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / ".github" / "save_history.sh"
OLD = "date,forecast\n2026-12-23,clear\n2026-12-24,clear\n"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
for who in ("AUTHOR", "COMMITTER"):
    ENV.update({f"GIT_{who}_NAME": "Test", f"GIT_{who}_EMAIL": "test@example.com"})


class SaveHistory(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.git(self.folder, "init", "-q", "--bare", "-b", "main", "github")
        self.git(self.folder, "init", "-q", "-b", "main", "phone")
        self.phone = self.folder / "phone"
        self.git(self.phone, "remote", "add", "origin", f"file://{self.folder}/github")
        for text in ("first", "second"):
            (self.phone / "config.json").write_text(text)
            (self.phone / "history.csv").write_text(OLD)
            self.change_on_github(self.phone)
        self.run_a, self.run_b = self.start_run("a"), self.start_run("b")

    def git(self, folder, *args):
        return subprocess.run(["git", *args], cwd=folder, env=ENV, check=True, capture_output=True, text=True).stdout

    def change_on_github(self, folder):
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-q", "-m", "change")
        self.git(folder, "push", "-q", "origin", "main")

    def start_run(self, name):
        """The same steps as actions/checkout: only the newest commit, on a branch that tracks GitHub."""
        run = self.folder / name
        self.git(self.folder, "init", "-q", "-b", "main", name)
        self.git(run, "remote", "add", "origin", f"file://{self.folder}/github")
        self.git(run, "fetch", "-q", "--depth=1", "origin", "+refs/heads/main:refs/remotes/origin/main")
        self.git(run, "checkout", "-q", "-B", "main", "refs/remotes/origin/main")
        return run

    def save(self, run, history):
        (run / "history.csv").write_text(history)
        result = subprocess.run(["bash", SCRIPT], cwd=run, env=ENV, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def on_github(self, file):
        return self.git(self.folder / "github", "show", f"main:{file}")

    def test_normal_evening(self):
        self.save(self.run_a, OLD + "2026-12-25,Fog\n")
        self.assertEqual(self.on_github("history.csv"), OLD + "2026-12-25,Fog\n")

    def test_change_merged_during_the_run(self):
        (self.phone / "config.json").write_text("new spot")
        self.change_on_github(self.phone)
        self.save(self.run_a, OLD + "2026-12-25,Fog\n")
        self.assertEqual(self.on_github("history.csv"), OLD + "2026-12-25,Fog\n")
        self.assertEqual(self.on_github("config.json"), "new spot")

    def test_two_runs_with_different_forecasts(self):
        self.save(self.run_a, OLD + "2026-12-25,Fog\n")
        self.save(self.run_b, OLD + "2026-12-25,Mist\n")
        self.assertEqual(self.on_github("history.csv"), OLD + "2026-12-25,Mist\n")

    def test_two_runs_with_the_same_forecast(self):
        self.save(self.run_a, OLD + "2026-12-25,Fog\n")
        self.save(self.run_b, OLD + "2026-12-25,Fog\n")
        self.assertEqual(self.on_github("history.csv"), OLD + "2026-12-25,Fog\n")


if __name__ == "__main__":
    unittest.main()
