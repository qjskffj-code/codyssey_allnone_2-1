"""데이터 모델(dataclass).

저장 파일의 한 줄(JSON 객체) ↔ 파이썬 객체 변환(to_dict / from_dict)을 담당한다.
from_dict 는 파일에서 읽은 값도 검증하므로, 누군가 파일을 손으로 잘못 고쳐도
잘못된 데이터가 계산에 섞이지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from budget_app import validators as v

TxType = Literal["income", "expense"]


@dataclass
class Transaction:
    """거래 1건."""

    id: str
    type: TxType
    date: str  # YYYY-MM-DD
    amount: int  # 항상 양수, 수입/지출 구분은 type 으로
    category: str
    memo: str = ""
    tags: list[str] = field(default_factory=list)
    recurring_id: Optional[str] = None  # 반복 내역으로 자동 생성된 경우 규칙 id

    @property
    def month(self) -> str:
        return self.date[:7]

    @property
    def is_expense(self) -> bool:
        return self.type == "expense"

    def sort_key(self) -> tuple[str, str]:
        """최신순 정렬 기준: 날짜가 같으면 나중에 만든(id가 큰) 거래가 먼저."""
        return (self.date, self.id)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "type": self.type,
            "date": self.date,
            "amount": self.amount,
            "category": self.category,
            "memo": self.memo,
            "tags": list(self.tags),
        }
        if self.recurring_id:
            data["recurring_id"] = self.recurring_id
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Transaction:
        tx_id = str(data["id"]).strip()
        if not tx_id:
            raise ValueError("id가 비어 있습니다")
        return cls(
            id=tx_id,
            type=v.parse_type(data["type"]),  # type: ignore[arg-type]
            date=v.parse_date(data["date"]),
            amount=v.parse_amount(data["amount"]),
            category=v.normalize_category(data["category"]),
            memo=v.parse_memo(data.get("memo")),
            tags=v.parse_tags(data.get("tags")),
            recurring_id=data.get("recurring_id") or None,
        )


@dataclass(frozen=True)
class Category:
    name: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Category:
        return cls(name=v.normalize_category(data["name"]))


@dataclass(frozen=True)
class Budget:
    month: str  # YYYY-MM
    amount: int

    def to_dict(self) -> dict[str, Any]:
        return {"month": self.month, "amount": self.amount}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Budget:
        return cls(month=v.parse_month(data["month"]), amount=v.parse_amount(data["amount"]))


@dataclass(frozen=True)
class RecurringRule:
    """보너스: 매월 반복되는 내역(월급, 월세, 용돈 등)의 규칙."""

    id: str
    day: int  # 1~31, 그 달에 없는 날짜면 말일로 생성
    type: TxType
    category: str
    amount: int
    memo: str = ""
    tags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "day": self.day,
            "type": self.type,
            "category": self.category,
            "amount": self.amount,
            "memo": self.memo,
            "tags": list(self.tags),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RecurringRule:
        day = int(data["day"])
        if not 1 <= day <= 31:
            raise ValueError("day는 1~31 사이여야 합니다")
        return cls(
            id=str(data["id"]),
            day=day,
            type=v.parse_type(data["type"]),  # type: ignore[arg-type]
            category=v.normalize_category(data["category"]),
            amount=v.parse_amount(data["amount"]),
            memo=v.parse_memo(data.get("memo")),
            tags=tuple(v.parse_tags(data.get("tags"))),
        )


@dataclass(frozen=True)
class SearchFilter:
    """search / export 에서 쓰는 검색 조건. 값이 None 이면 그 조건은 검사하지 않는다."""

    date_from: Optional[str] = None
    date_to: Optional[str] = None
    category: Optional[str] = None
    type: Optional[str] = None
    keyword: Optional[str] = None
    tag: Optional[str] = None

    def matches(self, tx: Transaction) -> bool:
        if self.date_from and tx.date < self.date_from:
            return False
        if self.date_to and tx.date > self.date_to:
            return False
        if self.category and tx.category != self.category:
            return False
        if self.type and tx.type != self.type:
            return False
        if self.keyword and self.keyword.lower() not in tx.memo.lower():
            return False
        if self.tag and self.tag.lower() not in (t.lower() for t in tx.tags):
            return False
        return True


@dataclass
class MonthlySummary:
    month: str
    income: int = 0
    expense: int = 0
    count: int = 0
    top_categories: list[tuple[str, int]] = field(default_factory=list)
    budget: Optional[int] = None

    @property
    def balance(self) -> int:
        return self.income - self.expense

    @property
    def usage_rate(self) -> Optional[float]:
        """예산 대비 지출 비율(%). 예산이 없으면 None."""
        if not self.budget:
            return None
        return self.expense / self.budget * 100

    @property
    def over_budget(self) -> int:
        """예산 초과 금액(초과하지 않았으면 0)."""
        if not self.budget:
            return 0
        return max(0, self.expense - self.budget)


@dataclass
class ImportResult:
    imported: int = 0
    skipped: int = 0
    problems: list[tuple[int, str]] = field(default_factory=list)  # (CSV 줄 번호, 사유)
    committed: bool = False  # True: 파일에 반영됨 / False: 전체 취소(롤백)
