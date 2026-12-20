"""Stable, typed error hierarchy for SweepGauge.

Public API never prints or exits; CLI alone maps these to process status codes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Diagnostic:
    code: str
    message: str
    location: str | None = None
    remediation: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "location": self.location,
            "remediation": self.remediation,
            "details": self.details,
        }


class SweepGaugeError(Exception):
    """Base class. Every instance carries a stable code and structured location."""

    default_code = "SWEEPGAUGE_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        location: str | None = None,
        remediation: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.diagnostic = Diagnostic(
            code=code or self.default_code,
            message=message,
            location=location,
            remediation=remediation,
            details=details or {},
        )

    @property
    def code(self) -> str:
        return self.diagnostic.code

    def to_dict(self) -> dict[str, Any]:
        return self.diagnostic.to_dict()


class ConfigError(SweepGaugeError):
    default_code = "CONFIG_INVALID"


class InputError(SweepGaugeError):
    default_code = "INPUT_INVALID"


class BackendUnavailableError(SweepGaugeError):
    default_code = "BACKEND_UNAVAILABLE"


class MeasurementError(SweepGaugeError):
    default_code = "MEASUREMENT_FAILED"


class PlannerError(SweepGaugeError):
    default_code = "PLANNER_FAILED"


class OutputError(SweepGaugeError):
    default_code = "OUTPUT_FAILED"


class PoseRangeError(SweepGaugeError):
    default_code = "POSE_OUT_OF_RANGE"


class CliSyntaxError(SweepGaugeError):
    default_code = "CLI_SYNTAX"
