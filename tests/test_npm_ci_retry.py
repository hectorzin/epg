import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci" / "npm-ci-retry.sh"


class NpmCiRetryTests(unittest.TestCase):
    def run_script(self, directory: Path, npm_body: str):
        directory.mkdir(parents=True, exist_ok=True)
        bin_dir = directory / "bin"
        bin_dir.mkdir()
        npm = bin_dir / ("npm.cmd" if os.name == "nt" else "npm")
        if os.name == "nt":
            npm.write_text(npm_body, encoding="utf-8")
        else:
            npm.write_text("#!/usr/bin/env python3\n" + npm_body, encoding="utf-8")
            npm.chmod(0o755)
        project = directory / "upstream"
        project.mkdir()
        env = os.environ.copy()
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
        env["RUNNER_TEMP"] = str(directory)
        return subprocess.run(
            ["bash", str(SCRIPT), str(project)], capture_output=True, text=True, env=env, check=False
        )

    def test_retries_transient_eexist_then_succeeds_with_isolated_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            result = self.run_script(
                root,
                'import os, pathlib, sys\n'
                'p = pathlib.Path(os.environ["RUNNER_TEMP"]) / "args"\n'
                'p.write_text(p.read_text() + "attempt\\n" if p.exists() else "attempt\\n")\n'
                'if p.read_text().count("attempt") < 2: print("EEXIST", file=sys.stderr); sys.exit(1)\n',
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "args").read_text(encoding="utf-8").count("attempt"), 2)
            self.assertFalse(list(root.glob("npm-ci-cache.*")))

    def test_does_not_retry_permanent_errors_and_caps_transient_retries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            permanent = self.run_script(
                root / "permanent",
                'import sys\nprint("invalid lockfile", file=sys.stderr)\nsys.exit(1)\n',
            )
            self.assertEqual(permanent.returncode, 1)
            self.assertEqual(len(list((root / "permanent").glob("npm-ci-cache.*"))), 0)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            transient = self.run_script(
                root,
                'import os, pathlib, sys\n'
                'p = pathlib.Path(os.environ["RUNNER_TEMP"]) / "args"\n'
                'p.write_text(p.read_text() + "attempt\\n" if p.exists() else "attempt\\n")\n'
                'print("EEXIST", file=sys.stderr)\nsys.exit(1)\n',
            )
            self.assertEqual(transient.returncode, 1)
            self.assertEqual((root / "args").read_text(encoding="utf-8").count("attempt"), 3)


if __name__ == "__main__":
    unittest.main()
