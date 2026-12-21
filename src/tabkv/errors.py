"""Structured exception hierarchy and machine-readable error codes for TabKV."""

from typing import Any


class TabKVError(Exception):
    """Base exception for all TabKV parsing errors."""

    code: str = "TABKV_ERROR"

    def __init__(self, message: str, line_num: int | None = None) -> None:
        self.message = message
        self.line_num = line_num
        super().__init__(self._full_message())

    def to_dict(self) -> dict[str, Any]:
        """Structured machine-readable error payload for agents."""
        return {
            "code": self.code,
            "line": self.line_num,
            "message": self.message,
        }

    def _full_message(self) -> str:
        if self.line_num is not None:
            return f"Line {self.line_num}: {self.message}"
        return self.message

    def __str__(self) -> str:
        return self._full_message()

    def __repr__(self) -> str:
        if self.line_num is not None:
            return (
                f"{self.__class__.__name__}(message={self.message!r}, "
                f"line_num={self.line_num})"
            )
        return f"{self.__class__.__name__}(message={self.message!r})"


class TabKVSyntaxError(TabKVError):
    """Raised when TabKV syntax rules are violated."""

    code = "SYNTAX_ERROR"


class TabKVTypeError(TabKVError):
    """Raised when type conversion fails."""

    code = "TYPE_ERROR"

    def __init__(
        self,
        message: str,
        line_num: int | None = None,
        value: Any = None,
        expected_type: str | None = None,
        key: str | None = None,
    ) -> None:
        super().__init__(message, line_num)
        self.value = value
        self.expected_type = expected_type
        self.key = key

    def to_dict(self) -> dict[str, Any]:
        """Returns error payload including optional key, expected type, and value."""
        data = super().to_dict()
        if self.key is not None:
            data["key"] = self.key
        if self.expected_type is not None:
            data["expected_type"] = self.expected_type
        if self.value is not None:
            data["value"] = self.value
        return data

    def __str__(self) -> str:
        base_message = super().__str__()
        if self.key and self.value is not None and self.expected_type:
            return (
                f"{base_message} (Value: {self.value!r}, "
                f"Key: {self.key!r}, Expected Type: {self.expected_type!r})"
            )
        return base_message


class TabKVRefError(TabKVError):
    """Raised when a variable reference is invalid (e.g., undefined, circular)."""

    code = "REF_ERROR"
