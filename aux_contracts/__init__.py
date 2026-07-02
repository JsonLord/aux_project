"""aux_contracts — shared Pydantic models (personas, requests, reports).

The single vocabulary the API surface and the simulation engine speak.
"""
from aux_contracts.models import (  # noqa: F401
    FocusGroup,
    FocusGroupSummary,
    GeneratePersonasRequest,
    GeneratePersonasResponse,
    ListFocusGroupsResponse,
    PersonaProfile,
    SimulationMode,
    SimulationParameters,
    SimulationStatus,
    StartSimulationRequest,
)
