"""Regression coverage for the Web bright-object rule with standalone caches."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "src7_AstsearchR_afterReCOIAS/reject_bright_known_asteroids_from_report.py"


def record(packed, e, a, u):
    return f"{packed:7s}{'':63s}{e:>9s}{'':13s}{a:>11s}  {u}\n"


def observation(packed):
    field = packed.ljust(12) if len(packed) == 5 else packed.rjust(12)
    return field + "  C2026 02 01.12345 12 34 56.78 +03 21 01.23         17.0 r      T09\n"


class BrightObjectExemptionTests(unittest.TestCase):
    def run_stage(self, root, bright_names):
        cache = root / "bright_asteroid_MPC_names_in_the_field.txt"
        original = "\n".join(bright_names) + "\n"
        cache.write_text(original)
        repo = root / "pre_repo.txt"
        repo.write_text("".join(map(observation, ("00042", "_QC0000", "00043", "~0000", "00099", "00123"))))
        result = subprocess.run(
            [sys.executable, str(STAGE)], cwd=root,
            env=dict(os.environ, HOME=str(root), PYTHONPATH=str(ROOT / "COIASlibs")),
            capture_output=True, text=True, check=True,
        )
        self.assertEqual((root / "error.txt").read_text().splitlines()[-1].split()[0], "0",
                         result.stdout + result.stderr)
        self.assertEqual(cache.read_text(), original)
        return repo.read_text(), result.stdout

    def test_old_candidate_list_and_presplit_list_keep_same_rows(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            catalog = root / ".coias/param/MPCORB.DAT"
            catalog.parent.mkdir(parents=True)
            catalog.write_text(
                "Synthetic MPCORB catalogue\n"
                + record("00042", "0.5000000", "2.6000001", "1")
                + record("_QC0000", "0.5000000", "2.6000000", "0")
                + record("00043", "0.1000000", "3.0000000", "2")
                + record("~0000", "", "", "F")
            )
            expected = "".join(map(observation, ("_QC0000", "00043", "~0000", "00123")))
            self.assertEqual(self.run_stage(root, ("00042", "_QC0000", "00043", "~0000", "00099"))[0], expected)
            self.assertEqual(self.run_stage(root, ("00042", "00099"))[0], expected)

    def test_missing_catalog_uses_original_filter(self):
        with TemporaryDirectory() as temp:
            result, stdout = self.run_stage(Path(temp), ("00042", "_QC0000", "00099"))
            self.assertEqual(result, "".join(map(observation, ("00043", "~0000", "00123"))))
            self.assertIn("MPCORB.DAT not found", stdout)


    def test_unreadable_catalog_uses_original_filter(self):
        for problem in ("directory", "invalid encoding"):
            with self.subTest(problem=problem), TemporaryDirectory() as temp:
                root = Path(temp)
                catalog = root / ".coias/param/MPCORB.DAT"
                catalog.parent.mkdir(parents=True)
                if problem == "directory":
                    catalog.mkdir()
                else:
                    catalog.write_bytes(record("00042", "0.5", "2.6", "2").encode("ascii") + b"\xff")
                result, stdout = self.run_stage(root, ("00042", "_QC0000", "00099"))
                self.assertEqual(result, "".join(map(observation, ("00043", "~0000", "00123"))))
                self.assertIn("Cannot read MPCORB.DAT", stdout)


if __name__ == "__main__":
    unittest.main()
