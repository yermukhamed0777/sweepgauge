"""SweepGauge: auditable single-axis STEP clearance verification."""

from typing import TYPE_CHECKING

from ._version import __version__
from .analysis import Result, analyze, write_report
from .assembly import analyze_assembly
from .comparison import compare
from .config import load_config
from .errors import (
    BackendUnavailableError,
    ConfigError,
    Diagnostic,
    InputError,
    MeasurementError,
    OutputError,
    PlannerError,
    PoseRangeError,
    SweepGaugeError,
)
from .geometry.xde import import_assembly
from .manufacturing import Tolerances, optimize, tolerance
from .mechanism import Assembly, load_assembly
from .motion import pose_matrix, rotate_point, translate_point
from .resolution import refine, resolve
from .revision import compare_assemblies
from .simulation import simulate

if TYPE_CHECKING:
    from .thermal import ThermalAssemblyReport, analyze_thermal_assembly

__all__ = [
    "Assembly",
    "BackendUnavailableError",
    "ConfigError",
    "Diagnostic",
    "InputError",
    "MeasurementError",
    "OutputError",
    "PlannerError",
    "PoseRangeError",
    "Result",
    "SweepGaugeError",
    "ThermalAssemblyReport",
    "Tolerances",
    "__version__",
    "analyze",
    "analyze_assembly",
    "analyze_thermal_assembly",
    "compare",
    "compare_assemblies",
    "import_assembly",
    "load_assembly",
    "load_config",
    "optimize",
    "pose_matrix",
    "refine",
    "resolve",
    "rotate_point",
    "simulate",
    "tolerance",
    "translate_point",
    "write_report",
]


def __getattr__(name: str) -> object:
    if name in ("ThermalAssemblyReport", "analyze_thermal_assembly"):
        from . import thermal

        return getattr(thermal, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
