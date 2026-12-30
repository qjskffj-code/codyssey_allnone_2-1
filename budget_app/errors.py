"""프로그램 전용 예외.

모든 예외는 '원인(message)'과 '해결 힌트(hint)'를 함께 가진다.
CLI 계층의 데코레이터가 이 두 값을 사용자에게 출력하고 종료 코드를 정한다.
"""

from __future__ import annotations


class AppError(Exception):
    """사용자에게 보여줄 수 있는 오류의 공통 부모. 종료 코드 1."""

    exit_code: int = 1

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class ValidationError(AppError):
    """입력값이 형식/규칙에 맞지 않을 때 (날짜, 금액, 타입, 카테고리 등)."""


class NotFoundError(AppError):
    """없는 id, 없는 카테고리 등 대상 데이터가 존재하지 않을 때."""


class ConflictError(AppError):
    """사용 중인 카테고리 삭제, 중복 등록처럼 현재 상태와 충돌할 때."""


class ImportAbortedError(AppError):
    """CSV 가져오기의 치명적 오류. 가져오기 전체를 취소하며 저장 파일은 바뀌지 않는다."""

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(f"{message}. 가져오기를 전체 취소했습니다(저장된 거래 없음).", hint)


class DataFileError(AppError):
    """저장 파일이 손상되었거나 읽기/쓰기에 실패했을 때. 종료 코드 3."""

    exit_code = 3
