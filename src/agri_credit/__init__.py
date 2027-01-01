"""Agri credit assistant."""

import os

# The A2A SDK's own spans are deprecated and would only repeat the span of the KYC service.
os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")
