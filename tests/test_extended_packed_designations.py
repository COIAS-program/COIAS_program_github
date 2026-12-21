"""Regression coverage for the Web designation changes in standalone COIAS."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
LIBS = ROOT / "COIASlibs"
sys.path.insert(0, str(LIBS))

from changempc import (  # noqa: E402
    get_MPC_format_name_for_karifugo_asteroids,
    get_MPC_format_name_for_numbered_asteroids,
)
from sbpy_names import Names  # noqa: E402


def observation(field, day):
    return (
        field
        + f"  C2026 02 {day:02d}.12345 12 34 56.78 +03 21 01.23         "
        + "17.0 r      T09\n"
    )


class ExtendedPackedDesignationTests(unittest.TestCase):
    def run_stage(self, directory, script):
        result = subprocess.run(
            [sys.executable, str(ROOT / script)], cwd=directory,
            env=dict(os.environ, HOME=str(directory), PYTHONPATH=str(LIBS)),
            capture_output=True, text=True, check=True,
        )
        code = (directory / "error.txt").read_text().splitlines()[-1].split()[0]
        self.assertEqual(code, "0", result.stdout + result.stderr)

    def test_web_converters_keep_legacy_and_extended_codes(self):
        for name, packed in (
            ("1995AA1", "J95A01A"),
            ("2026 CA619", "K26Cz9A"),
            ("2026CA620", "_QC0000"),
            ("2040P-L", "PLS2040"),
        ):
            with self.subTest(name=name):
                self.assertEqual(get_MPC_format_name_for_karifugo_asteroids(name), packed)
        self.assertEqual(Names.from_packed("_QC0000"), "2026 CA620")
        self.assertEqual(get_MPC_format_name_for_numbered_asteroids("620000"), "~0000")

    def test_existing_object_selection_keeps_both_extended_fields(self):
        with TemporaryDirectory() as temp:
            p = Path(temp)
            known = [observation(field, 1) for field in ("     _QC0000", "~0000       ")]
            unselected = observation("     H000001", 1)
            (p / "mpc.txt").write_text("".join(known) + unselected)
            (p / "memo.txt").write_text("")
            self.run_stage(p, "src6_between_COIAS_and_ReCOIAS/prempedit2.py")
            self.assertEqual((p / "mpc2.txt").read_text(), "".join(sorted(known)))

    def test_report_reformat_preserves_the_80_column_designation_fields(self):
        with TemporaryDirectory() as temp:
            p = Path(temp)
            names = ("     _QC0000", "~0000       ", "     J95A01A")
            rows = [observation(field, i * 3 + day) for i, field in enumerate(names) for day in (1, 2, 3)]
            (p / "mpc4_automanual2.txt").write_text("".join(rows))
            (p / "param.txt").write_text("tp 0\n")
            self.run_stage(p, "src7_AstsearchR_afterReCOIAS/deldaburi4.py")
            result = (p / "mpc7.txt").read_text().splitlines()
            self.assertEqual([len(row) for row in result], [80] * 9)
            self.assertEqual([row[:12] for row in result], [row[:12] for row in rows])


if __name__ == "__main__":
    unittest.main()
