"""SweepGauge: auditable single-axis STEP clearance verification."""

from ._version import __version__
from .analysis import Result, analyze, write_report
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
from .motion import pose_matrix, rotate_point, translate_point

__all__ = [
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
    "__version__",
    "analyze",
    "compare",
    "load_config",
    "pose_matrix",
    "rotate_point",
    "translate_point",
    "write_report",
]
