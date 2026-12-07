"""Domain errors for the order and refund core."""


class DomainError(Exception):
    """Base exception for all domain rule violations."""


class OrderNotFoundError(DomainError):
    """Raised when an order cannot be found."""


class InvalidStateTransitionError(DomainError):
    """Raised when an operation is invalid for the order's current status."""


class CurrencyMismatchError(DomainError):
    """Raised when monetary values with different currencies are combined."""


class RefundLimitExceededError(DomainError):
    """Raised when a refund amount is non-positive or exceeds remaining balance."""


class RefundWindowExpiredError(DomainError):
    """Raised when a refund is requested outside the allowed time window."""


class InvalidQuantityError(DomainError):
    """Raised when an order item quantity is not positive."""
