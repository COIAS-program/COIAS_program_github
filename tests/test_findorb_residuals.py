import os
import runpy
import subprocess
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest import TestCase
from unittest.mock import Mock, patch


FINDORB = Path(__file__).resolve().parents[1] / "src7_AstsearchR_afterReCOIAS" / "findorb.py"


def observation(name, ra, dec):
    return f"{name:>12}  C2016 07 09.54220 {ra} {dec}         23.3 y      T09"


def run_fallback(rows, desktop):
    requests = ModuleType("requests")
    # Stubs prevent any network request. Record attempts to catch retry loops.
    requests.post = post = Mock(
        side_effect=ConnectionError("Web Find_Orb unavailable")
    )
    bs4 = ModuleType("bs4")
    bs4.BeautifulSoup = bs4.Comment = object
    param = ModuleType("PARAM")
    param.COIAS_DATA_PATH = "data"
    progress = ModuleType("print_progress")
    progress.print_progress = lambda **kwargs: None
    log = ModuleType("print_detailed_log")
    log.print_detailed_log = lambda values: None
    modules = {
        "requests": requests,
        "bs4": bs4,
        "PARAM": param,
        "print_progress": progress,
        "print_detailed_log": log,
    }

    with TemporaryDirectory() as directory:
        current = Path.cwd()
        try:
            os.chdir(directory)
            Path("mpc7.txt").write_text("\n".join(rows) + "\n", encoding="ascii")
            Path("result.txt").write_text("old residual\n", encoding="ascii")
            with patch.dict(sys.modules, modules), patch.object(
                subprocess, "run", side_effect=desktop
            ), redirect_stdout(StringIO()):
                runpy.run_path(str(FINDORB), run_name="__main__")
            if rows:
                assert post.call_count == 1
                assert post.call_args.kwargs["timeout"] == (10, 30)
            return (
                Path("mpc7.txt").read_text(encoding="ascii").splitlines(),
                Path("result.txt").read_text(encoding="ascii").splitlines(),
                Path("error.txt").read_text(encoding="ascii").split(),
            )
        finally:
            os.chdir(current)


class FindOrbResidualTests(TestCase):
    def test_local_residuals_keep_original_observations_when_reordered(self):
        dec_boundary = observation("K15KQ6W", "23 28 46.43", "+00 50 00.00")
        ra_boundary = observation("K15KQ6W", "00 00 00.00", "-03 00 00.00")
        other = observation("H000001", "10 22 33.44", "+01 23 45.67")
        rows = [dec_boundary, ra_boundary, other]
        suffixes = [" |      0.01     -0.02", " |      0.03     -0.04", " |      0.05     -0.06"]

        def desktop(args, **kwargs):
            self.assertEqual(kwargs["timeout"], 60)
            tagged = Path(args[1]).read_text(encoding="ascii").splitlines()
            self.assertNotEqual(Path(args[1]), Path("mpc7.txt"))
            self.assertEqual(len({row[72:77] for row in tagged}), len(rows))
            for source, temporary in zip(rows, tagged):
                self.assertEqual(source[:72] + source[77:], temporary[:72] + temporary[77:])
            # The first two observations share a designation and timestamp.
            # The third is regrouped by Find_Orb under a translated designation.
            output = [
                tagged[0].replace("+00 50 00.00", "+00 49 60.00"),
                tagged[1][:32] + "23 59 60.00 -02 59 60.00" + tagged[1][56:],
                tagged[2].replace("H000001", "K15KQ6W"),
            ]
            stdout = "".join(" " + output[i] + suffixes[i] + "\n" for i in (1, 2, 0))
            return subprocess.CompletedProcess(args, 0, stdout, "")

        original, result, error = run_fallback(rows, desktop)
        self.assertEqual(original, rows)
        self.assertEqual(result, [rows[i] + suffixes[i] for i in (1, 0, 2)])
        self.assertEqual(error, ["0", "75", "704"])

    def test_local_solver_can_skip_a_singleton_but_keep_other_objects(self):
        rows = [
            observation("K15KQ6W", "23 28 46.43", "+00 50 00.00"),
            observation("K15KQ6W", "23 28 46.67", "+00 50 03.50"),
            observation("H000001", "10 22 33.44", "+01 23 45.67"),
        ]
        suffix = " | 0.01 -0.02"

        def desktop(args, **kwargs):
            tagged = Path(args[1]).read_text(encoding="ascii").splitlines()
            self.assertEqual(len(tagged), 3)
            self.assertEqual(tagged[2][:12], rows[2][:12])
            return subprocess.CompletedProcess(
                args, 0, "".join(" " + row + suffix + "\n" for row in tagged[:2]), ""
            )

        original, result, error = run_fallback(rows, desktop)
        self.assertEqual(original, rows)
        self.assertEqual(result, [row + suffix for row in rows[:2]])
        self.assertEqual(error, ["0", "75", "704"])

    def test_unusable_residual_leaves_no_partial_output(self):
        rows = [
            observation("K15KQ6W", "23 28 46.43", "+00 50 00.00"),
            observation("K15KQ6W", "23 28 46.67", "+00 50 03.50"),
        ]

        for column, value in ((72, "XXXXX"), (64, "x")):
            with self.subTest(column=column):
                def desktop(args, **kwargs):
                    first, second = Path(args[1]).read_text(encoding="ascii").splitlines()
                    suffix = " |      0.01     -0.02\n"
                    invalid = second[:column] + value + second[column + len(value):]
                    stdout = " " + first + suffix + " " + invalid + suffix
                    return subprocess.CompletedProcess(args, 0, stdout, "")

                original, result, error = run_fallback(rows, desktop)
                self.assertEqual(original, rows)
                self.assertEqual(result, [])
                self.assertEqual(error, ["1", "75", "704"])


    def test_missing_nonfinite_and_timed_out_residuals_are_not_published(self):
        rows = [
            observation("K15KQ6W", "23 28 46.43", "+00 50 00.00"),
            observation("K15KQ6W", "23 28 46.67", "+00 50 03.50"),
        ]
        for failure, reason in (("missing", "75"), ("nonfinite", "75"), ("timeout", "76")):
            with self.subTest(failure=failure):
                def desktop(args, **kwargs):
                    if failure == "timeout":
                        raise subprocess.TimeoutExpired(args, kwargs["timeout"])
                    first, second = Path(args[1]).read_text(encoding="ascii").splitlines()
                    output = " " + first + " | 0.01 -0.02\n"
                    if failure == "nonfinite":
                        output += " " + second + " | nan -0.02\n"
                    return subprocess.CompletedProcess(args, 0, output, "")

                original, result, error = run_fallback(rows, desktop)
                self.assertEqual(original, rows)
                self.assertEqual(result, [])
                self.assertEqual(error, ["1", reason, "704"])

    def test_standalone_report_stops_before_consuming_stale_files(self):
        driver = FINDORB.with_name("AstsearchR_afterReCOIAS")
        libdir = FINDORB.parents[1] / "COIASlibs"
        for prior_stage_fails in (True, False):
            with self.subTest(prior_stage_fails=prior_stage_fails), TemporaryDirectory() as directory:
                workdir = Path(directory)
                (workdir / "PARAM").touch()
                for command in (
                    "print_progress.py", "mkparam", "apply_manual_delete_to_report.py",
                    "merge_manual", "apply_manual_name_modify.py", "deldaburi4.py",
                    "findorb.py", "delLargeZansa_and_modPrecision.py",
                ):
                    script = workdir / command
                    body = "exit 0"
                    if command == "deldaburi4.py" and prior_stage_fails:
                        body = 'echo "1 74 703" >> error.txt'
                    elif command == "findorb.py":
                        body = 'touch findorb-ran; echo "1 76 704" >> error.txt'
                    elif command == "delLargeZansa_and_modPrecision.py":
                        body = 'touch residual-filter-ran'
                    script.write_text("#!/bin/bash\n" + body + "\n")
                    script.chmod(0o755)
                env = dict(os.environ, PATH=f"{workdir}:{libdir}:" + os.environ["PATH"])
                result = subprocess.run(
                    ["bash", str(driver)], cwd=directory, env=env,
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, 74 if prior_stage_fails else 76, result.stdout + result.stderr)
                self.assertEqual((workdir / "findorb-ran").exists(), not prior_stage_fails)
                self.assertFalse((workdir / "residual-filter-ran").exists())
