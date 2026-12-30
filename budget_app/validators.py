"""입력값 검증 함수 모음.

대화형 입력, 옵션 인자, CSV 가져오기, 저장 파일 읽기가 모두 같은 규칙을 쓰도록
검증 로직을 한곳에 모았다. 실패하면 ValidationError(원인 + 힌트)를 던진다.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Iterable

from budget_app.errors import ValidationError

TX_TYPES: tuple[str, ...] = ("income", "expense")
_TYPE_ALIASES: dict[str, str] = {"수입": "income", "지출": "expense"}

MAX_AMOUNT = 1_000_000_000_000  # 1조 원: 오타로 인한 비정상 금액 방지
MAX_MEMO_LEN = 100
MAX_CATEGORY_LEN = 20

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MONTH_RE = re.compile(r"\d{4}-\d{2}")


def parse_date(text: str) -> str:
    """'YYYY-MM-DD' 문자열을 검증해 그대로 돌려준다."""
    value = str(text).strip()
    if not _DATE_RE.fullmatch(value):
        raise ValidationError("날짜 형식이 올바르지 않습니다 (YYYY-MM-DD).", "예: 2024-01-15")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ValidationError(
            f"존재하지 않는 날짜입니다: {value}",
            "월은 01~12, 일은 그 달의 마지막 날까지 입력하세요. 예: 2024-02-29",
        ) from None
    return value


def parse_month(text: str) -> str:
    """'YYYY-MM' 문자열을 검증해 그대로 돌려준다."""
    value = str(text).strip()
    if not _MONTH_RE.fullmatch(value):
        raise ValidationError("월 형식이 올바르지 않습니다 (YYYY-MM).", "예: 2024-01")
    try:
        datetime.strptime(value, "%Y-%m")
    except ValueError:
        raise ValidationError(f"존재하지 않는 월입니다: {value}", "월은 01~12 사이로 입력하세요.") from None
    return value


def parse_amount(text: str | int) -> int:
    """양의 정수 금액으로 변환한다. '15,000' '15000원' 표기도 허용한다."""
    if isinstance(text, bool):
        raise ValidationError("금액은 숫자여야 합니다.", "예: 15000")
    if isinstance(text, int):
        value = text
    else:
        raw = str(text).strip().replace(",", "").removesuffix("원").strip()
        if raw.startswith("-"):
            raise ValidationError("금액은 0보다 큰 양수여야 합니다.", "지출도 양수로 입력하고, 타입을 expense로 지정하세요.")
        if not raw.isdigit():
            raise ValidationError(f"금액은 양의 정수여야 합니다: {text!r}", "숫자만 입력하세요. 예: 15000")
        value = int(raw)
    if value <= 0:
        raise ValidationError("금액은 0보다 큰 양수여야 합니다.", "예: 15000")
    if value > MAX_AMOUNT:
        raise ValidationError("금액이 너무 큽니다 (최대 1조 원).", "0의 개수를 확인하세요.")
    return value


def parse_type(text: str) -> str:
    """거래 타입을 'income' 또는 'expense'로 정규화한다. '수입'/'지출'도 허용."""
    value = str(text).strip().lower()
    value = _TYPE_ALIASES.get(value, value)
    if value not in TX_TYPES:
        raise ValidationError(f"허용되지 않은 타입입니다: {text!r}", "income(수입) 또는 expense(지출) 중 하나를 입력하세요.")
    return value


def normalize_category(text: str) -> str:
    """카테고리 이름을 정규화한다(앞뒤 공백 제거, 영문 소문자)."""
    value = str(text).strip().lower()
    if not value:
        raise ValidationError("카테고리 이름이 비어 있습니다.", "예: food")
    if "," in value or "|" in value:
        raise ValidationError("카테고리 이름에 쉼표(,)나 |는 쓸 수 없습니다.", "예: food, 식비")
    if len(value) > MAX_CATEGORY_LEN:
        raise ValidationError(f"카테고리 이름은 {MAX_CATEGORY_LEN}자 이하여야 합니다.", "짧은 이름을 사용하세요.")
    return value


def parse_memo(text: str | None) -> str:
    value = "" if text is None else str(text).strip()
    if len(value) > MAX_MEMO_LEN:
        raise ValidationError(f"메모는 {MAX_MEMO_LEN}자 이하여야 합니다.", "메모를 줄여서 입력하세요.")
    return value


def parse_tags(text: str | Iterable[str] | None) -> list[str]:
    """'a, b,a' → ['a', 'b'] 처럼 쉼표로 나누고 공백·빈 값·중복을 제거한다."""
    if text is None:
        return []
    parts = text.split(",") if isinstance(text, str) else list(text)
    tags: list[str] = []
    for part in parts:
        tag = str(part).strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def check_date_range(date_from: str | None, date_to: str | None) -> None:
    if date_from and date_to and date_from > date_to:
        raise ValidationError(
            f"시작일({date_from})이 종료일({date_to})보다 늦습니다.",
            "-from 에는 더 이른 날짜를, -to 에는 더 늦은 날짜를 넣으세요.",
        )
