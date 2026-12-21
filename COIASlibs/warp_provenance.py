"""Verify standalone photometry's numbered warp-to-source pairing."""

from math import isclose
from pathlib import Path

from astropy.io import fits

SOURCE_KEY = "COIASRAW"
_TIME_KEYS = ("TIME-MID", "DATE-AVG")
_ID_KEYS = ("VISIT", "EXPID", "TRACT", "PATCH")
_WCS_KEYS = ("CRVAL1", "CRVAL2", "CRPIX1", "CRPIX2")


class WarpPairingError(ValueError):
    """The original exposure could not be verified."""


def _value(header, key):
    return str(header.get(key, "")).strip().casefold()


def _disagreement(binned, raw, science):
    """Compare metadata that binning carries over, never the derived JD."""
    for key in ("FILTER", *_TIME_KEYS, *_ID_KEYS):
        first, second = _value(binned, key), _value(raw, key)
        if first and second and first != second:
            return key
    if "NBIN" in binned:
        for key in _WCS_KEYS:
            if key in binned and key in science:
                original = float(science[key])
                if key.startswith("CRPIX"):
                    original /= float(binned["NBIN"])
                if not isclose(float(binned[key]), original, rel_tol=0, abs_tol=1e-7):
                    return key
    return None


def _legacy_match(binned, raw, science):
    return (
        bool(_value(binned, "FILTER") and _value(raw, "FILTER"))
        and any(_value(binned, k) and _value(raw, k) for k in _TIME_KEYS)
        and _disagreement(binned, raw, science) is None
    )


def _check_photometry_planes(hdus, filename):
    # Inspect the headers without decompressing the pixel arrays.
    shapes = []
    for index, label in ((1, "science"), (3, "variance")):
        try:
            hdu = hdus[index]
        except IndexError as exc:
            raise WarpPairingError(f"{filename}: missing {label} image (HDU {index}).") from exc
        if not isinstance(hdu, (fits.ImageHDU, fits.CompImageHDU)):
            raise WarpPairingError(f"{filename}: expected a {label} image in HDU {index}.")
        shape = hdu.shape
        if len(shape) != 2 or min(shape) <= 0:
            raise WarpPairingError(f"{filename}: HDU {index} must be a nonempty 2-D {label} image.")
        shapes.append(shape)
    if shapes[0] != shapes[1]:
        raise WarpPairingError(f"{filename}: science and variance image shapes do not match.")


def _check(binned_files, raw_files):
    if len(binned_files) != len(raw_files) or not binned_files:
        raise WarpPairingError(
            "binned files ({}) and unbinned files ({}) do not match "
            "or the input is empty.".format(len(binned_files), len(raw_files))
        )

    filenames = [Path(filename).name for filename in raw_files]
    if len(set(filenames)) != len(filenames):
        raise WarpPairingError("Duplicate original warp filenames.")
    originals = []
    for filename in raw_files:
        with fits.open(filename) as hdus:
            _check_photometry_planes(hdus, Path(filename).name)
            originals.append((hdus[0].header, hdus[1].header))
    for index, filename in enumerate(binned_files):
        header = fits.getheader(filename)
        name = filenames[index]
        expected = header.get(SOURCE_KEY)
        if expected is not None and expected != name:
            raise WarpPairingError(f"{filename}: expected {expected!r}, found {name!r}.")
        mismatch = _disagreement(header, *originals[index])
        if mismatch:
            raise WarpPairingError(f"{filename} and {name}: {mismatch} does not match.")
        if expected is None:
            matches = [
                i for i, original in enumerate(originals)
                if _legacy_match(header, *original)
            ]
            if matches != [index]:
                raise WarpPairingError(
                    f"{filename}: cannot uniquely verify legacy pairing with {name}."
                )


def verify_warp_pairing(binned_files, raw_files):
    """Reject wrong or ambiguous source pairs before standalone photometry."""
    try:
        _check(binned_files, raw_files)
    except (OSError, IndexError, TypeError, ValueError, ZeroDivisionError) as exc:
        raise WarpPairingError(
            f"{exc} Restore the original warps and rerun binning and masking "
            "in a clean working directory. Previous results have not been updated."
        ) from exc
