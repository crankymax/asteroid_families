"""
Units and conversions. REBOUND runs with G = 1, lengths in AU, masses in solar masses,
so one year is 2π time units.
"""
import numpy as np

TWO_PI = 2 * np.pi
AU_M = 1.495978707e11
M_SOL_KG = 1.98847e30
DAYS_PER_YEAR = 365.25
# AU/day -> AU/(yr/2π)
AU_PER_DAY_TO_SIM = DAYS_PER_YEAR / TWO_PI


def yr_to_sim(years):
    return np.asarray(years) * TWO_PI if np.ndim(years) else float(years) * TWO_PI


def sim_to_yr(t):
    return np.asarray(t) / TWO_PI if np.ndim(t) else float(t) / TWO_PI


def diameter_m(abs_mag, albedo):
    """Diameter in metres from absolute magnitude H and geometric albedo p_v"""
    return 1329e3 * 10 ** (-np.asarray(abs_mag) / 5) / np.sqrt(albedo)


def mass_msol(diam_m, density_gcm3):
    """Mass in solar masses of a sphere of diameter diam_m (metres) and density in g/cm³"""
    volume_m3 = (4 / 3) * np.pi * (np.asarray(diam_m) / 2) ** 3
    return volume_m3 * density_gcm3 * 1e3 / M_SOL_KG


def radius_au(diam_m):
    return np.asarray(diam_m) / 2 / AU_M
