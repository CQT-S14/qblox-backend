"""Current schedule emulator; instruction-level emulation is a separate milestone."""

from .schedule import FeedbackError, SimulationResult, simulate

__all__ = ["FeedbackError", "SimulationResult", "simulate"]
