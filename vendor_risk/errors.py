"""Errors a person can act on. Messages must never include an API key."""


class VendorRiskError(Exception):
    """Bad input, missing configuration, or a failed model call."""


class ConfigError(VendorRiskError):
    """Bad input or missing configuration. The command exits with status 2."""


class ApiError(VendorRiskError):
    """The model call failed. The command exits with status 1."""
