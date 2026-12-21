#!/usr/bin/env python3
# -*- coding: UTF-8 -*-
"""Classify bright asteroids without changing mpc2edb output."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class OrbitInfo:
    perihelion_distance: Optional[float]
    uncertainty_parameter: str


def load_mpcorb_orbits(mpcorb_path, candidates):
    """Load MPCORB rows for bright objects present in this report."""
    orbits = {}
    with open(mpcorb_path, "r") as input_file:
        for line in input_file:
            packed_name = line[0:7].strip()
            if packed_name not in candidates:
                continue

            uncertainty_parameter = line[105:106].strip()
            try:
                eccentricity = float(line[70:79])
                semimajor_axis = float(line[92:103])
                perihelion_distance = semimajor_axis * (1.0 - eccentricity)
            except ValueError:
                perihelion_distance = None

            orbits[packed_name] = OrbitInfo(
                perihelion_distance=perihelion_distance,
                uncertainty_parameter=uncertainty_parameter,
            )
    return orbits


def protected_reason(packed_name, orbits):
    """Return the protection reason, or None when the object remains bright."""
    orbit = orbits.get(packed_name)
    if orbit is None:
        # Keep the historical behaviour when MPCORB lookup fails.
        return None

    if (
        orbit.perihelion_distance is not None
        and orbit.perihelion_distance <= 1.3
    ):
        return "neo"

    uncertainty_parameter = orbit.uncertainty_parameter
    if uncertainty_parameter in ("E", "F"):
        return "uncertain"
    if uncertainty_parameter.isdigit() and int(uncertainty_parameter) >= 2:
        return "uncertain"
    return None
