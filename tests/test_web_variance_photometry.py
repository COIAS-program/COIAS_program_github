"""Offline regression tests for the standalone photometry entry points."""

import importlib.machinery
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
from astropy.io import fits

ROOT = Path(__file__).resolve().parents[1]


def run_stage(directory, script, *args, stdin=None, expected_codes=(0,), expected_status=0):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "COIASlibs")
    env["MPLBACKEND"] = "Agg"
    env["MPLCONFIGDIR"] = str(directory / "mpl")
    env["HOME"] = str(directory)
    error_path = directory / "error.txt"
    error_path.unlink(missing_ok=True)
    proc = subprocess.run(
        [sys.executable, str(ROOT / script), *args],
        cwd=directory,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=40,
        env=env,
    )
    assert proc.returncode in expected_codes, proc.stdout + proc.stderr
    assert error_path.exists(), proc.stdout + proc.stderr
    assert all(int(line.split()[0]) == expected_status for line in error_path.read_text().splitlines()), (
        proc.stdout + proc.stderr
    )
    return proc.stdout


def synthetic_warp(root, name, flux, variance, x, y, date, band):
    primary = fits.PrimaryHDU()
    primary.header["FILTER"] = band
    primary.header["TIME-MID"] = date
    primary.header["FLUXMAG0"] = 10.0**10
    science = np.zeros((96, 96))
    # Web #85 maps a binned aperture center with x * NBIN.
    x, y = int(x * 2), int(y * 2)
    science[y:y+2, x:x+2] = flux / 4
    img = fits.ImageHDU(science)
    img.header.update(
        {
            "RADESYS": "ICRS",
            "CRPIX1": 48.0,
            "CRPIX2": 48.0,
            "CD1_1": -1 / 3600,
            "CD2_2": 1 / 3600,
            "CRVAL1": 30.0,
            "CRVAL2": 0.0,
            "CTYPE1": "RA---TAN",
            "CTYPE2": "DEC--TAN",
            "LTV1": 0.0,
            "LTV2": 0.0,
            "INHERIT": True,
            "EXTTYPE": "IMAGE",
            "CRVAL1A": 0.0,
            "CRVAL2A": 0.0,
            "CRPIX1A": 0.0,
            "CRPIX2A": 0.0,
            "CTYPE1A": "LINEAR",
            "CTYPE2A": "LINEAR",
            "CUNIT1A": "deg",
            "CUNIT2A": "deg",
        }
    )
    mask = fits.ImageHDU(np.zeros(science.shape, dtype=np.int16))
    mask.header["HIERARCH MP_DETECTED"] = 0
    mask.header["HIERARCH MP_DETECTED_NEGATIVE"] = 1
    var = np.full(science.shape, variance)
    fits.HDUList([primary, img, mask, fits.ImageHDU(var)]).writeto(root / name)


def stage_images(directory, dates):
    (directory / "progress.txt").write_text("photometry 0 100\n")
    filters = ("Z", "G", "R")
    names = [f"warp-HSC-{band}-100-3,5-{visit}.fits" for visit, band in enumerate(filters, 200)]
    fluxes = (400, 420, 460)
    for image, (name, flux, date, band) in enumerate(zip(names, fluxes, dates, filters)):
        synthetic_warp(directory, name, flux, 4.0 * (image + 1), 20 + image, 24, date, band)
    result = run_stage(
        directory, "src2_startsearch2R/binning.py", stdin="2\n", expected_codes=(2,)
    )
    assert "2x2 binning mode." in result
    run_stage(directory, "src2_startsearch2R/subm2.py", "2")
    return names, fluxes


def test_manual_multinight_color_order_and_missing_original(tmp_path):
    dates = [f"2024-01-0{i}T00:00:00" for i in (1, 2, 3)]
    names, fluxes = stage_images(tmp_path, dates)
    memo = ""
    for image in range(3):
        x = 20 + image
        memo += (
            f"H000001 {image} {x+0.25} 24.125 "
            f"{x-0.875} 23.125 {x+1.125} 23.125 {x+1.125} 25.125\n"
        )
    (tmp_path / "memo_manual.txt").write_text(memo)
    script = "src8_astsearch_manual/photometry_manual_objects.py"
    run_stage(tmp_path, script)
    rows = [line.split() for line in (tmp_path / "listb3.txt").read_text().splitlines()]
    assert [row[8] for row in rows] == ["Z", "G", "R"]
    assert [row[6] for row in rows] == ["20.25", "21.25", "22.25"]
    assert np.allclose([float(row[7]) for row in rows], 24.125, atol=0.006)
    assert [float(row[4]) for row in rows] == [round(25 - 2.5 * np.log10(f), 3) for f in fluxes]
    assert np.allclose([float(row[5]) for row in rows], [1.0857 * np.sqrt(16 * 4 * i) / f
                       for i, f in enumerate(fluxes, 1)], atol=0.001)
    # The original basename survives both binning and masking.
    for i, name in enumerate(names, 1):
        assert fits.getheader(tmp_path / f"warp{i:02d}_bin_nonmask.fits")["COIASRAW"] == name
    saved = (tmp_path / "listb3.txt").read_bytes()
    original = tmp_path / names[1]
    original_bytes = original.read_bytes()
    with fits.open(original, mode="update") as hdus:
        del hdus[3]
    logged = run_stage(tmp_path, script, expected_codes=(1,), expected_status=1)
    assert "missing variance image (HDU 3)" in logged
    assert (tmp_path / "listb3.txt").read_bytes() == saved
    original.write_bytes(original_bytes)

    with original.open("r+b") as stream:
        stream.write((tmp_path / names[0]).read_bytes())
    logged = run_stage(tmp_path, script, expected_codes=(1,), expected_status=1)
    assert "FILTER does not match" in logged
    assert (tmp_path / "listb3.txt").read_bytes() == saved

    # The normal workflow always stages raw files; a cache with only the
    # numbered binned products must be restaged, never silently re-paired.
    (tmp_path / names[1]).unlink()
    logged = run_stage(tmp_path, script, expected_codes=(1,), expected_status=1)
    assert "binned files (3) and unbinned files (2) do not match" in logged
    assert (tmp_path / "listb3.txt").read_bytes() == saved


def test_automatic_detection_rejects_bad_variance(tmp_path):
    suffixes = importlib.machinery.EXTENSION_SUFFIXES
    if not any((ROOT / "src5_astsearch_new" / f"mktracklet_opt{s}").exists() for s in suffixes):
        pytest.skip("build mktracklet_opt (python setup12.py build_ext --inplace) first")

    dates = [f"2024-01-01T00:0{i}:00" for i in (0, 3, 6)]
    names, fluxes = stage_images(tmp_path, dates)
    (tmp_path / "param.txt").write_text("nd 3\nvt 1.5\nvl 0.3\nar 3\n")
    for image in range(3):
        (tmp_path / f"warp{image+1:02d}_bin.dat").write_text(
            f"X_IMAGE Y_IMAGE MAG_BEST\n{21+image}.0 25.0 18.4\n"
        )
    script = "src5_astsearch_new/astsearch1M2_optimized.py"
    run_stage(tmp_path, script)
    parsed = [line.split() for line in (tmp_path / "listb2.txt").read_text().splitlines()]
    assert [int(row[9]) for row in parsed] == [0, 1, 2]
    assert [float(row[4]) for row in parsed] == [round(25 - 2.5 * np.log10(f), 3) for f in fluxes]
    with fits.open(tmp_path / names[1], mode="update") as hdus:
        hdus[3].data[48, 42] = np.nan
    run_stage(tmp_path, script)
    remaining = [line.split() for line in (tmp_path / "listb2.txt").read_text().splitlines()]
    assert [int(row[9]) for row in remaining] == [0, 2]
    saved = (tmp_path / "listb2.txt").read_bytes()
    original = tmp_path / names[1]
    original_bytes = original.read_bytes()
    with fits.open(original, mode="update") as hdus:
        del hdus[3]
    logged = run_stage(tmp_path, script, expected_codes=(1,), expected_status=1)
    assert "missing variance image (HDU 3)" in logged
    assert (tmp_path / "listb2.txt").read_bytes() == saved
    original.write_bytes(original_bytes)

    with original.open("r+b") as stream:
        stream.write((tmp_path / names[0]).read_bytes())
    logged = run_stage(tmp_path, script, expected_codes=(1,), expected_status=1)
    assert "FILTER does not match" in logged
    assert (tmp_path / "listb2.txt").read_bytes() == saved


def test_report_filter_rejects_malformed_magnitudes_and_outliers(tmp_path):
    # This stage writes only a local report candidate. It cannot submit/email it.
    mags = ["18.0", "0nan", "18.1", "18.3", "20.0", "nan"]
    text = "".join(
        f"H000001 C2024 01 12.{i:05d} 02 00 40.21 +12 31 43.37 {mag} g T09\n"
        for i, mag in enumerate(mags, 1)
    )
    (tmp_path / "mpc4_automanual2.txt").write_text(text)
    (tmp_path / "param.txt").write_text("tp 0\n")
    run_stage(tmp_path, "src7_AstsearchR_afterReCOIAS/deldaburi4.py")
    rows = (tmp_path / "mpc7.txt").read_text().splitlines()
    assert len(rows) == 3
    assert [float(row.split()[-3]) for row in rows] == [18.0, 18.1, 18.3]
