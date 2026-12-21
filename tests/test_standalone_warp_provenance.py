"""Header-only checks using the same FITS pairing code as both entry points."""

from pathlib import Path
import subprocess
import sys

from astropy.io import fits
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "COIASlibs"))
from warp_provenance import SOURCE_KEY, WarpPairingError, verify_warp_pairing


def make_pair(root, visit, index, stamp=False, duplicate=False):
    original = root / f"warp-HSC-Z-10069-3,5-{visit}.fits"
    binned = root / f"warp{index:02d}_bin_nonmask.fits"
    primary = fits.PrimaryHDU(header=fits.Header([
        ("DATE-AVG", f"2020-01-30T14:{0 if duplicate else index:02d}:25.000"),
        ("FILTER", "z"),
    ]))
    science = fits.ImageHDU(header=fits.Header([("CRPIX1", 40.0), ("CRVAL1", 31.0)]))
    fits.HDUList([primary, science]).writeto(original)
    header = primary.header.copy()
    header.update(NBIN=2, CRPIX1=20.0, CRVAL1=31.0, JD=2458879.0 + index)
    if stamp:
        header[SOURCE_KEY] = original.name
    fits.PrimaryHDU(header=header).writeto(binned)
    return binned, original


@pytest.mark.parametrize("stamp", [False, True])
def test_correct_pairing_uses_source_headers_not_derived_jd(tmp_path, stamp):
    binned, raw = zip(*(make_pair(tmp_path, visit, i, stamp)
                        for i, visit in enumerate((207268, 207276), 1)))
    verify_warp_pairing(binned, raw)
    with pytest.raises(WarpPairingError, match="does not match|expected"):
        verify_warp_pairing(binned, raw[::-1])
    with pytest.raises(WarpPairingError, match="Duplicate original"):
        verify_warp_pairing(binned, (raw[0], raw[0]))
    with pytest.raises(WarpPairingError, match="binned files"):
        verify_warp_pairing(binned, raw[:1])


def test_stamp_does_not_trust_a_filename_with_different_contents(tmp_path):
    (one, first), (two, second) = [make_pair(tmp_path, n, i, True)
                                    for i, n in enumerate((207268, 207276), 1)]
    first.write_bytes(second.read_bytes())
    with pytest.raises(WarpPairingError, match="DATE-AVG does not match"):
        verify_warp_pairing((one, two), (first, second))


def test_legacy_missing_or_ambiguous_pairing_requires_restaging(tmp_path):
    (one, first), (two, second) = [make_pair(tmp_path, n, i, duplicate=True)
                                    for i, n in enumerate((207268, 207276), 1)]
    with pytest.raises(WarpPairingError, match="cannot uniquely verify legacy"):
        verify_warp_pairing((one, two), (first, second))
    with fits.open(first, mode="update") as hdus:
        del hdus[0].header["DATE-AVG"]
    with pytest.raises(WarpPairingError, match="rerun binning and masking"):
        verify_warp_pairing((one, two), (first, second))


def test_legacy_same_timestamp_wrong_patch_is_rejected_by_wcs(tmp_path):
    binned, raw = make_pair(tmp_path, 207268, 1)
    with fits.open(raw, mode="update") as hdus:
        hdus[1].header["CRPIX1"] += 100
    with pytest.raises(WarpPairingError, match="CRPIX1 does not match"):
        verify_warp_pairing((binned,), (raw,))


@pytest.mark.parametrize(
    "launcher, stage, next_stage",
    [
        ("src5_astsearch_new/astsearch_new", "astsearch1M2_optimized.py", "match2D.py"),
        ("src8_astsearch_manual/AstsearchR_after_manual", "photometry_manual_objects.py", "match2E.py"),
    ],
)
def test_launcher_stops_on_failed_pairing(tmp_path, launcher, stage, next_stage, monkeypatch):
    for command in ("print_progress.py", "mkparam", "make_gathered_search_astB.py"):
        path = tmp_path / command
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
    path = tmp_path / stage
    path.write_text("#!/bin/sh\necho 'Original image verification failed'\nexit 1\n")
    path.chmod(0o755)
    path = tmp_path / next_stage
    path.write_text("#!/bin/sh\ntouch must-not-run\n")
    path.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    result = subprocess.run(["bash", str(ROOT / launcher)], cwd=tmp_path,
                            text=True, capture_output=True, timeout=10)
    assert result.returncode == 1
    assert "Original image verification failed" in result.stdout
    assert not (tmp_path / "must-not-run").exists()
