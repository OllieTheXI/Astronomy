"""Shared Pint registry, including sourced conventional solar units."""

import pint

unit_registry = pint.UnitRegistry()
unit_registry.define(
    "solar_radius = 6.957e8 * meter = R_sun = solar_radii"
)
unit_registry.define(
    "solar_luminosity = 3.828e26 * watt = L_sun = solar_luminosities"
)
unit_registry.define(
    "solar_mass = 1.98841e30 * kilogram = M_sun = solar_masses"
)
