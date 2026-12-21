"""SweepGauge: auditable single-axis STEP clearance verification."""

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
from .manufacturing import Tolerances, optimize, tolerance
from .mechanism import Assembly, load_assembly
from .motion import pose_matrix, rotate_point, translate_point
from .resolution import refine, resolve
from .revision import compare_assemblies
from .simulation import simulate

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
    "Tolerances",
    "__version__",
    "analyze",
    "analyze_assembly",
    "compare",
    "compare_assemblies",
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
