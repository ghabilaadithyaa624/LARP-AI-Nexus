"""Local inference gateway, shared compute governor, and evidence-backed model router."""
from backend.inference.governor import (
    ComputeBlockedError,
    ComputeBusyError,
    EmergencyStopActiveError,
    InferencePlan,
    ResourceBlockedError,
    SharedComputeGovernor,
)
from backend.inference.ollama_gateway import (
    InferenceCancelledError,
    LicenseAssessment,
    OllamaGateway,
    OllamaGatewayError,
    classify_license,
    ollama_endpoint,
    remote_ollama_model,
)
from backend.inference.router import (
    ROLE_PROFILES,
    IntelligenceRouter,
    ModelChoice,
    RoutingError,
)

__all__ = [
    "ComputeBlockedError",
    "ComputeBusyError",
    "EmergencyStopActiveError",
    "InferenceCancelledError",
    "InferencePlan",
    "IntelligenceRouter",
    "LicenseAssessment",
    "ModelChoice",
    "OllamaGateway",
    "OllamaGatewayError",
    "ROLE_PROFILES",
    "ResourceBlockedError",
    "RoutingError",
    "SharedComputeGovernor",
    "classify_license",
    "ollama_endpoint",
    "remote_ollama_model",
]
