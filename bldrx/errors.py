"""Typed exception hierarchy and POSIX exit codes for bldrx."""

from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    """Standard POSIX exit codes returned by the bldrx CLI."""

    OK = 0
    ERROR = 1
    DRIFT = 2


class BldrxError(Exception):
    """Base exception for all bldrx domain errors."""

    code: str = "BLDRX_ERROR"
    exit_code: ExitCode = ExitCode.ERROR

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def to_dict(self) -> dict[str, str | int]:
        """Return a machine-readable representation of this error."""
        payload: dict[str, str | int] = {
            "code": self.code,
            "message": self.message,
            "exit_code": int(self.exit_code),
        }
        if self.hint is not None:
            payload["hint"] = self.hint
        return payload


class ConfigError(BldrxError):
    """Raised when .bldrx.toml or lockfile configuration is invalid."""

    code = "CONFIG_ERROR"


class TemplateNotFoundError(BldrxError):
    """Raised when a requested template or license cannot be resolved."""

    code = "TEMPLATE_NOT_FOUND"


class SecurityError(BldrxError):
    """Raised when a path traversal, symlink escape, or unsafe archive is detected."""

    code = "SECURITY_ERROR"


class RenderError(BldrxError):
    """Raised when template rendering fails or exceeds safety limits."""

    code = "RENDER_ERROR"


class MergeError(BldrxError):
    """Raised when file merging fails or encounters an unresolvable conflict."""

    code = "MERGE_ERROR"


class ManifestError(BldrxError):
    """Raised when manifest creation or verification fails."""

    code = "MANIFEST_ERROR"
    exit_code = ExitCode.DRIFT


class TransactionError(BldrxError):
    """Raised when an atomic write transaction or backup restore fails."""

    code = "TRANSACTION_ERROR"


class ValidationError(BldrxError):
    """Raised when template or configuration validation fails."""

    code = "VALIDATION_ERROR"
    exit_code = ExitCode.DRIFT


class PluginError(BldrxError):
    """Raised when plugin installation, verification, or loading fails."""

    code = "PLUGIN_ERROR"
