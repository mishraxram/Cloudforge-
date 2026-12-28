"""Typed errors. The CLI turns these into clean messages, never tracebacks
for expected operator errors."""
from __future__ import annotations


class CloudAILaunchError(Exception):
    """Base class for expected, user-actionable errors."""


class PaidConfirmationRequired(CloudAILaunchError):
    """Raised when provisioning would create paid resources without explicit
    confirmation (spec section 5/6: never provision paid resources silently)."""


class BudgetExceeded(CloudAILaunchError):
    """Raised when the estimated cost exceeds the user's budget cap."""


class NotAuthenticated(CloudAILaunchError):
    """Raised when a provider API key / official CLI login is missing."""


class ProviderError(CloudAILaunchError):
    """Wraps a provider API failure, preserving the provider's message."""


class CompatibilityError(CloudAILaunchError):
    """Raised when a model cannot fit the selected hardware."""


class ConfigPreservationError(CloudAILaunchError):
    """Raised when an agent adapter would have to overwrite an existing
    setting and the user has not approved overwriting it."""


class InvalidModelId(CloudAILaunchError):
    """Raised when a user-supplied model id could be misinterpreted by a
    remote shell (audit P2-2: never execute unvalidated input)."""


class UnsafeRemoteInput(CloudAILaunchError):
    """Raised when a remote destination path contains shell metacharacters
    (audit P2-2). `~` expansion is kept working by refusing unsafe paths
    outright instead of quoting them."""
