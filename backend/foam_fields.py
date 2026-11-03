"""Time-averaged pimpleFoam wind fields for the paper's figure scripts.

The cases are built and run by campus-pollen-app/cfd/build_paper_foam_cases.py
(k-omega SST URANS at the viscosity of air, freestream outer boundary, U
averaged after the wakes develop). mean_uv grids a case's UMean onto the
caller's linspace grid, caching the result next to the case.
"""
import os
import subprocess

import numpy as np

RUNS = os.path.expanduser("~/cfd_runs/paper_foam")
STEADY_RUNS = os.path.expanduser("~/cfd_runs/paper_steady")
CFD = os.path.expanduser(
    "~/Library/CloudStorage/OneDrive-Illumina,Inc/Documents/cursor/campus-pollen-app/cfd")
PVPYTHON = "/Applications/ParaView-6.2.0.app/Contents/bin/pvpython"


def case_name(scene, wind_from, speed):
    return f"{scene}_{wind_from:03.0f}_{speed:g}"


def mean_uv(scene, wind_from, speed, xs, ys):
    """UMean (u east, v north; m/s) on meshgrid(xs, ys); xs, ys symmetric linspaces."""
    case = os.path.join(RUNS, case_name(scene, wind_from, speed))
    out = os.path.join(case, f"mean_{len(xs)}x{len(ys)}.npz")
    if not os.path.exists(out):
        subprocess.run([PVPYTHON, os.path.join(CFD, "export_mean_grid.py"), case, out,
                        repr(float(xs[-1])), repr(float(ys[-1])), str(len(xs)), str(len(ys))],
                       check=True)
    d = np.load(out)
    return d["u"].astype(float), d["v"].astype(float)


def steady_uv(scene, wind_from, speed, xs, ys):
    """Iteration-averaged simpleFoam UMean (cfd/build_paper_steady_cases.py) on meshgrid(xs, ys)."""
    case = os.path.join(STEADY_RUNS, case_name(scene, wind_from, speed))
    out = os.path.join(case, f"avg_{len(xs)}x{len(ys)}.npz")
    if not os.path.exists(out):
        subprocess.run([PVPYTHON, os.path.join(CFD, "export_mean_grid.py"), case, out,
                        repr(float(xs[-1])), repr(float(ys[-1])), str(len(xs)), str(len(ys))],
                       check=True)
    d = np.load(out)
    return d["u"].astype(float), d["v"].astype(float)
