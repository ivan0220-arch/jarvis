from enum import StrEnum

from development_manager.knowledge.error_record import ErrorRecord


class ErrorCategory(StrEnum):
    SYNTAX = "syntax"
    LOGIC = "logic"
    INFRASTRUCTURE = "infrastructure"
    SECURITY = "security"
    DATA = "data"
    ENGINEERING = "engineering"
    UNKNOWN = "unknown"


class ErrorClassifier:
    _COMMON = {
        "STARTUP_FAILED": ErrorCategory.INFRASTRUCTURE,
        "TIMEOUT": ErrorCategory.INFRASTRUCTURE,
        "CONNECTION_FAILED": ErrorCategory.INFRASTRUCTURE,
        "RESOURCE_LIMIT": ErrorCategory.INFRASTRUCTURE,
        "ACCESS_DENIED": ErrorCategory.SECURITY,
        "AUTHENTICATION_FAILED": ErrorCategory.SECURITY,
        "SIGNATURE_INVALID": ErrorCategory.SECURITY,
        "INVALID_DATA": ErrorCategory.DATA,
        "DATA_CORRUPTION": ErrorCategory.DATA,
    }

    _SOFTWARE = {
        "SYNTAX_ERROR": ErrorCategory.SYNTAX,
        "LOGIC_ERROR": ErrorCategory.LOGIC,
    }

    _ENGINEERING = {
        "DIMENSION_MISMATCH",
        "DESIGN_RULE_VIOLATION",
        "CALCULATION_ERROR",
        "SPECIFICATION_MISMATCH",
    }

    @classmethod
    def classify(cls, record):
        if type(record) is not ErrorRecord:
            raise TypeError("Invalid error record")

        code = record.error_code.upper()
        domain = record.domain.lower()

        if code in cls._COMMON:
            return cls._COMMON[code]

        if domain == "software":
            return cls._SOFTWARE.get(code, ErrorCategory.UNKNOWN)

        if domain in {
            "cad", "fire_alarm", "cctv",
            "electrical", "mechanical",
        } and code in cls._ENGINEERING:
            return ErrorCategory.ENGINEERING

        return ErrorCategory.UNKNOWN
