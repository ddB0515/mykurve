"""Exceptions."""


class MyKurveApiException(Exception):
    """Base exception for mykurve API"""


class NotAuthenticated(MyKurveApiException):
    """Not authenticated exception."""


class ApiException(MyKurveApiException, RuntimeError):
    """Kurve answered with an unexpected status code, or the login request failed.

    Also a RuntimeError, which these errors were before, so existing handlers still catch it.
    """


class AuthenticationFailed(MyKurveApiException):
    """Authentication failed."""


class MfaCodeRequired(MyKurveApiException):
    """Account requires a 2FA code but none or secret was provided."""
