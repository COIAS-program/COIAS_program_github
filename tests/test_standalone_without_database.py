"""Exercise both standalone entry points without Web database imports."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
PREDICT = "src5_astsearch_new/make_predicted_disp.py"
DEDUP = "src7_AstsearchR_afterReCOIAS/del_duplicated_line_from_pre_repo.py"


def run_stage(tmp_path, script):
    # Fail immediately if the Web-only dependency gets imported.
    (tmp_path / "COIAS_MySQL.py").write_text(
        "raise AssertionError('Standalone code imported the Web database module')\n"
    )
    (tmp_path / "error.txt").touch()
    env = dict(os.environ, HOME=str(tmp_path), PYTHONPATH=os.pathsep.join(
        (str(tmp_path), str(ROOT / "COIASlibs"))
    ))
    command = [sys.executable, str(ROOT / script)]
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True,
                            text=True, check=True, timeout=20)
    return (tmp_path / "error.txt").read_text().splitlines()[-1].split()[0], result.stdout


def test_standalone_skips_database_predictions(tmp_path):
    status, output = run_stage(tmp_path, PREDICT)
    assert status == "0", output


@pytest.mark.parametrize("report", [b"", b"local observation one\r\nlocal observation two\n"])
def test_standalone_passes_report_to_next_stage(tmp_path, report):
    (tmp_path / "pre_repo.txt").write_bytes(report)
    status, output = run_stage(tmp_path, DEDUP)
    assert status == "0", output
    assert (tmp_path / "pre_repo2.txt").read_bytes() == report


def test_standalone_does_not_create_report_from_missing_input(tmp_path):
    status, output = run_stage(tmp_path, DEDUP)
    assert status == "1", output
    assert not (tmp_path / "pre_repo2.txt").exists()
