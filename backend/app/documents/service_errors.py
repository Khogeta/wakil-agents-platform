"""أخطاء معالجة المستندات مع رموز حالة HTTP عربية."""
from __future__ import annotations


class DocumentError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class DocumentNotFoundError(DocumentError):
    def __init__(self, message: str = "المستند المطلوب غير موجود.") -> None:
        super().__init__(message, status_code=404)
