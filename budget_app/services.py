"""서비스 계층: 가계부의 업무 규칙.

CLI(입출력 화면)와 저장소(파일)를 모른 채로도 테스트할 수 있도록,
'무엇을 검사하고 어떤 순서로 저장하는가'만 여기에 둔다.
예) 카테고리 존재 확인, id 발급, 월별 집계, 예산 사용률, 사용 중 카테고리 삭제 정책
"""

from __future__ import annotations

import calendar
import csv
import heapq
import re
import shutil
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Optional

from budget_app import validators as v
from budget_app.errors import ConflictError, DataFileError, NotFoundError, ValidationError
from budget_app.models import (
    Budget,
    ImportResult,
    MonthlySummary,
    RecurringRule,
    SearchFilter,
    Transaction,
)
from budget_app.storage import (
    BUDGETS_FILE,
    CATEGORIES_FILE,
    DATA_FILES,
    META_FILE,
    RECURRING_FILE,
    TRANSACTIONS_FILE,
    BudgetStore,
    CategoryStore,
    JsonlFile,
    RecurringStore,
    SequenceStore,
    TransactionRepository,
    atomic_write_text,
)

# 카테고리 파일이 비어 있으면 자동으로 만드는 기본 카테고리 (미션 '안 A')
DEFAULT_CATEGORIES: tuple[str, ...] = (
    "food", "transport", "rent", "shopping", "culture", "allowance", "salary", "etc",
)

CSV_COLUMNS: tuple[str, ...] = ("date", "type", "category", "amount", "memo", "tags")
CSV_REQUIRED: tuple[str, ...] = ("date", "type", "category", "amount")
IMPORT_CHUNK = 1000  # 가져오기 시 한 번에 저장하는 최대 건수

_TX_ID_RE = re.compile(r"TX-(\d+)")
_RC_ID_RE = re.compile(r"RC-(\d+)")


def format_tx_id(number: int) -> str:
    return f"TX-{number:06d}"


class LedgerService:
    """가계부 기능 전체를 제공하는 서비스."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.transactions = TransactionRepository(JsonlFile(data_dir / TRANSACTIONS_FILE))
        self.categories = CategoryStore(JsonlFile(data_dir / CATEGORIES_FILE))
        self.budgets = BudgetStore(JsonlFile(data_dir / BUDGETS_FILE))
        self.recurring = RecurringStore(JsonlFile(data_dir / RECURRING_FILE))
        self.sequence = SequenceStore(data_dir / META_FILE)
        self.notices: list[str] = []  # 초기화 안내 메시지 (CLI 가 출력)
        self._initialize()

    # ------------------------------------------------------------------ 초기화
    def _initialize(self) -> None:
        if self.data_dir.exists() and not self.data_dir.is_dir():
            raise DataFileError(
                f"저장 폴더 경로가 파일입니다: {self.data_dir}",
                "-data-dir 옵션으로 다른 폴더를 지정하세요.",
            )
        # app.log 때문에 폴더가 먼저 생길 수 있으므로, '저장 파일이 하나도 없는가'로 첫 실행을 판단한다.
        first_run = not any((self.data_dir / name).exists() for name in DATA_FILES)
        created = [
            store.file.path.name
            for store in (self.transactions, self.categories, self.budgets, self.recurring)
            if store.file.ensure()
        ]
        if first_run:
            self.notices.append(f"첫 실행입니다. 저장 파일을 새로 만들었습니다: {self.data_dir}")
        elif created:
            self.notices.append(f"없던 저장 파일을 만들었습니다: {', '.join(created)}")
        if not any(True for _ in self.categories.iter_all()):
            self.categories.add_many(DEFAULT_CATEGORIES)
            self.notices.append("카테고리가 비어 있어 기본 카테고리를 만들었습니다: " + ", ".join(DEFAULT_CATEGORIES))

    # ------------------------------------------------------------------ 카테고리
    def category_names(self) -> list[str]:
        return self.categories.names()

    def require_category(self, name: str) -> str:
        """등록된 카테고리인지 확인하고 정규화된 이름을 돌려준다."""
        normalized = v.normalize_category(name)
        names = self.category_names()
        if normalized not in names:
            raise ValidationError(
                f"등록되지 않은 카테고리입니다: {normalized}",
                f"등록된 카테고리: {', '.join(names)} / 새로 만들려면: python -m budget_app category add",
            )
        return normalized

    def category_usage(self) -> list[tuple[str, int]]:
        """(카테고리, 사용 중인 거래 수) 목록. 거래 파일은 한 번만 스트리밍한다."""
        counts: dict[str, int] = defaultdict(int)
        for tx in self.transactions.iter_all():
            counts[tx.category] += 1
        return [(name, counts.get(name, 0)) for name in self.category_names()]

    def add_category(self, name: str) -> str:
        normalized = v.normalize_category(name)
        if self.categories.exists(normalized):
            raise ConflictError(f"이미 있는 카테고리입니다: {normalized}", "python -m budget_app category list 로 목록을 확인하세요.")
        self.categories.add(normalized)
        return normalized

    def remove_category(self, name: str, replace_with: Optional[str] = None) -> int:
        """카테고리를 삭제한다. 사용 중이면 replace_with 가 있어야 하고, 옮긴 거래 수를 돌려준다."""
        target = v.normalize_category(name)
        names = self.category_names()
        if target not in names:
            raise NotFoundError(f"없는 카테고리입니다: {target}", f"등록된 카테고리: {', '.join(names)}")
        if len(names) == 1:
            raise ConflictError("카테고리는 최소 1개가 남아 있어야 합니다.", "새 카테고리를 먼저 추가한 뒤 삭제하세요.")

        new_name: Optional[str] = None
        if replace_with is not None:
            new_name = v.normalize_category(replace_with)
            if new_name == target:
                raise ValidationError("대체 카테고리가 삭제할 카테고리와 같습니다.", "다른 카테고리를 지정하세요.")
            if new_name not in names:
                raise NotFoundError(f"대체 카테고리가 등록되어 있지 않습니다: {new_name}", "먼저 category add 로 등록하세요.")

        tx_count = self.transactions.count_by_category(target)
        rule_count = self.recurring.count_by_category(target)
        if (tx_count or rule_count) and new_name is None:
            raise ConflictError(
                f"'{target}' 카테고리를 쓰는 거래 {tx_count}건, 반복 내역 {rule_count}건이 있어 삭제할 수 없습니다.",
                f"대체 카테고리를 지정하세요. 예: category remove -name {target} -replace etc",
            )
        moved = 0
        if new_name is not None:
            # 거래를 먼저 옮기고 카테고리를 지운다. 중간에 멈춰도 '카테고리 없는 거래'는 생기지 않는다.
            moved = self.transactions.rename_category(target, new_name)
            self.recurring.rename_category(target, new_name)
        self.categories.remove(target)
        return moved

    # ------------------------------------------------------------------ 거래 추가/조회
    def _max_tx_number(self) -> int:
        numbers = (int(m.group(1)) for tx in self.transactions.iter_all() if (m := _TX_ID_RE.fullmatch(tx.id)))
        return max(numbers, default=0)

    def _new_tx_ids(self, count: int) -> list[str]:
        first = self.sequence.reserve("transaction", self._max_tx_number, count)
        return [format_tx_id(n) for n in range(first, first + count)]

    def build_transaction(
        self,
        tx_id: str,
        *,
        type: str,
        date: str,
        amount: str | int,
        category: str,
        memo: str | None = "",
        tags: str | list[str] | None = None,
        recurring_id: Optional[str] = None,
        categories: Optional[list[str]] = None,
    ) -> Transaction:
        """모든 필드를 검증해 Transaction 을 만든다 (저장은 하지 않음)."""
        if categories is None:
            category = self.require_category(category)
        else:
            category = v.normalize_category(category)
            if category not in categories:
                raise ValidationError(f"등록되지 않은 카테고리입니다: {category}", "먼저 category add 로 등록하세요.")
        return Transaction(
            id=tx_id,
            type=v.parse_type(type),  # type: ignore[arg-type]
            date=v.parse_date(date),
            amount=v.parse_amount(amount),
            category=category,
            memo=v.parse_memo(memo),
            tags=v.parse_tags(tags),
            recurring_id=recurring_id,
        )

    def add_transaction(self, **fields: Any) -> Transaction:
        draft = self.build_transaction("TX-PENDING", **fields)  # id 발급 전에 먼저 검증
        tx = replace(draft, id=self._new_tx_ids(1)[0])
        self.transactions.add_many([tx])
        return tx

    def iter_matching(self, flt: SearchFilter) -> Iterator[Transaction]:
        """조건에 맞는 거래만 흘려보내는 제너레이터 (저장 순서)."""
        return (tx for tx in self.transactions.iter_all() if flt.matches(tx))

    def list_recent(self, limit: int) -> list[Transaction]:
        """최신순 상위 limit 건.

        heapq.nlargest 는 제너레이터를 한 건씩 받으며 '지금까지 가장 최신인 limit 건'만
        유지하므로, 거래가 100만 건이어도 메모리에는 limit 건만 남는다.
        """
        return heapq.nlargest(limit, self.transactions.iter_all(), key=Transaction.sort_key)

    def search(self, flt: SearchFilter, limit: Optional[int] = None) -> list[Transaction]:
        v.check_date_range(flt.date_from, flt.date_to)
        matches = self.iter_matching(flt)
        if limit is not None:
            return heapq.nlargest(limit, matches, key=Transaction.sort_key)
        return sorted(matches, key=Transaction.sort_key, reverse=True)

    # ------------------------------------------------------------------ 수정/삭제
    def get_transaction(self, tx_id: str) -> Transaction:
        tx = self.transactions.get(tx_id.strip())
        if tx is None:
            raise NotFoundError(
                f"없는 거래 id입니다: {tx_id}",
                "python -m budget_app list 또는 search 로 id를 확인하세요. 예: TX-000012",
            )
        return tx

    def update_transaction(self, tx_id: str, changes: dict[str, Any]) -> tuple[Transaction, Transaction]:
        """바꿀 필드만 받아 수정한다. (수정 전, 수정 후)를 돌려준다."""
        if not changes:
            raise ValidationError(
                "수정할 항목이 없습니다.",
                "예: update -id TX-000012 -amount 18000 -memo 저녁",
            )
        before = self.get_transaction(tx_id)
        merged = {**before.to_dict(), **changes}
        after = self.build_transaction(
            before.id,
            type=merged["type"],
            date=merged["date"],
            amount=merged["amount"],
            category=merged["category"],
            memo=merged.get("memo"),
            tags=merged.get("tags"),
            recurring_id=before.recurring_id,
        )
        if not self.transactions.replace(after):  # 확인 직후 다른 곳에서 지워진 경우
            raise NotFoundError(f"없는 거래 id입니다: {tx_id}", "list 로 id를 다시 확인하세요.")
        return before, after

    def delete_transaction(self, tx_id: str) -> Transaction:
        deleted = self.transactions.delete(tx_id.strip())
        if deleted is None:
            raise NotFoundError(
                f"없는 거래 id입니다: {tx_id}",
                "python -m budget_app list 또는 search 로 id를 확인하세요. 예: TX-000012",
            )
        return deleted

    # ------------------------------------------------------------------ 요약/예산
    def summarize(self, month: str, top: int) -> MonthlySummary:
        """한 달 치를 스트리밍으로 집계한다 (거래를 쌓아 두지 않고 합계만 갱신)."""
        month = v.parse_month(month)
        summary = MonthlySummary(month=month)
        by_category: dict[str, int] = defaultdict(int)
        for tx in self.transactions.iter_all():
            if tx.month != month:
                continue
            summary.count += 1
            if tx.is_expense:
                summary.expense += tx.amount
                by_category[tx.category] += tx.amount
            else:
                summary.income += tx.amount
        summary.top_categories = heapq.nlargest(top, by_category.items(), key=lambda kv: (kv[1], kv[0]))
        budget = self.budgets.get(month)
        summary.budget = budget.amount if budget else None
        return summary

    def set_budget(self, month: str, amount: str | int) -> tuple[Budget, bool]:
        budget = Budget(month=v.parse_month(month), amount=v.parse_amount(amount))
        replaced = self.budgets.set(budget)
        return budget, replaced

    def get_budget(self, month: str) -> Optional[Budget]:
        return self.budgets.get(v.parse_month(month))

    def list_budgets(self) -> list[Budget]:
        return sorted(self.budgets.iter_all(), key=lambda b: b.month)

    # ------------------------------------------------------------------ CSV 내보내기/가져오기
    def export_csv(self, out: Path, flt: SearchFilter, force: bool = False) -> int:
        v.check_date_range(flt.date_from, flt.date_to)
        if out.exists() and out.is_dir():
            raise ValidationError(f"출력 경로가 폴더입니다: {out}", "파일 이름까지 지정하세요. 예: -out export.csv")
        if out.exists() and not force:
            raise ConflictError(f"이미 있는 파일입니다: {out}", "다른 이름을 쓰거나, 덮어쓰려면 -force 를 붙이세요.")
        count = 0

        def write(f: Any) -> None:
            nonlocal count
            writer = csv.writer(f)
            writer.writerow(CSV_COLUMNS)
            for tx in self.iter_matching(flt):  # 스트리밍: 한 건씩 읽어 바로 쓴다
                writer.writerow([tx.date, tx.type, tx.category, tx.amount, tx.memo, ",".join(tx.tags)])
                count += 1

        atomic_write_text(out, write, newline="")
        return count

    def import_csv(self, src: Path) -> ImportResult:
        if not src.exists():
            raise NotFoundError(f"가져올 파일이 없습니다: {src}", "경로를 확인하세요. 예: -from import.csv")
        if src.is_dir():
            raise ValidationError(f"가져올 경로가 폴더입니다: {src}", "CSV 파일 경로를 지정하세요.")
        result = ImportResult()
        categories = self.category_names()
        pending: list[Transaction] = []

        def flush() -> None:
            if not pending:
                return
            ids = self._new_tx_ids(len(pending))
            self.transactions.add_many(replace(tx, id=new_id) for tx, new_id in zip(pending, ids, strict=True))
            result.imported += len(pending)
            pending.clear()

        try:
            with src.open("r", encoding="utf-8-sig", newline="") as f:  # utf-8-sig: 엑셀 BOM 허용
                reader = csv.DictReader(f)
                header = [h.strip() for h in (reader.fieldnames or [])]
                missing = [c for c in CSV_REQUIRED if c not in header]
                if missing:
                    raise ValidationError(
                        f"CSV 헤더에 필수 컬럼이 없습니다: {', '.join(missing)}",
                        "첫 줄은 date,type,category,amount,memo,tags 형식이어야 합니다 (README 참고).",
                    )
                reader.fieldnames = header
                for row in reader:
                    line = reader.line_num
                    try:
                        values = {k: (row.get(k) or "").strip() for k in CSV_COLUMNS}
                        for col in CSV_REQUIRED:
                            if not values[col]:
                                raise ValidationError(f"{col} 값이 비어 있습니다")
                        pending.append(
                            self.build_transaction("TX-PENDING", categories=categories, **values)
                        )
                    except ValidationError as e:
                        result.skipped += 1
                        result.problems.append((line, e.message))
                        continue
                    if len(pending) >= IMPORT_CHUNK:
                        flush()
        except UnicodeDecodeError:
            flush()
            raise ValidationError(
                f"CSV 파일을 UTF-8로 읽을 수 없습니다: {src}",
                "엑셀에서 'CSV UTF-8(쉼표로 분리)' 형식으로 다시 저장하세요.",
            ) from None
        except csv.Error as e:
            flush()
            raise ValidationError(f"CSV 형식 오류: {e}", "따옴표가 짝이 맞는지 확인하세요.") from None
        flush()
        return result

    # ------------------------------------------------------------------ 보너스: 백업
    def backup(self) -> tuple[Path, list[str]]:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self.data_dir / "backups" / f"backup_{stamp}"
        suffix = 1
        while target.exists():
            suffix += 1
            target = self.data_dir / "backups" / f"backup_{stamp}_{suffix}"
        target.mkdir(parents=True)
        copied = []
        for name in DATA_FILES:
            path = self.data_dir / name
            if path.exists():
                shutil.copy2(path, target / name)
                copied.append(name)
        return target, copied

    # ------------------------------------------------------------------ 보너스: 반복 내역
    def _max_rule_number(self) -> int:
        numbers = (int(m.group(1)) for r in self.recurring.iter_all() if (m := _RC_ID_RE.fullmatch(r.id)))
        return max(numbers, default=0)

    def add_rule(self, *, day: str | int, type: str, category: str, amount: str | int,
                 memo: str = "", tags: str | None = None) -> RecurringRule:
        try:
            day_num = int(str(day).strip())
        except ValueError:
            day_num = 0
        if not 1 <= day_num <= 31:
            raise ValidationError("날짜(일)는 1~31 사이 숫자여야 합니다.", "예: 25 (그 달에 없는 날이면 말일에 생성)")
        rule = RecurringRule(
            id="RC-PENDING",
            day=day_num,
            type=v.parse_type(type),  # type: ignore[arg-type]
            category=self.require_category(category),
            amount=v.parse_amount(amount),
            memo=v.parse_memo(memo),
            tags=tuple(v.parse_tags(tags)),
        )
        number = self.sequence.reserve("recurring", self._max_rule_number)
        rule = replace(rule, id=f"RC-{number:03d}")
        self.recurring.add(rule)
        return rule

    def list_rules(self) -> list[RecurringRule]:
        return list(self.recurring.iter_all())

    def remove_rule(self, rule_id: str) -> RecurringRule:
        rule = self.recurring.get(rule_id.strip())
        if rule is None:
            raise NotFoundError(f"없는 반복 내역 id입니다: {rule_id}", "python -m budget_app recurring list 로 확인하세요.")
        self.recurring.remove(rule.id)
        return rule

    def apply_rules(self, month: str) -> tuple[list[Transaction], list[RecurringRule]]:
        """month 에 반복 내역을 생성한다. 이미 만든 규칙은 건너뛴다(두 번 실행해도 중복 없음)."""
        month = v.parse_month(month)
        rules = self.list_rules()
        if not rules:
            raise NotFoundError("등록된 반복 내역이 없습니다.", "먼저 python -m budget_app recurring add 로 등록하세요.")
        done = {tx.recurring_id for tx in self.transactions.iter_all() if tx.month == month and tx.recurring_id}
        year, mon = map(int, month.split("-"))
        last_day = calendar.monthrange(year, mon)[1]
        todo = [r for r in rules if r.id not in done]
        skipped = [r for r in rules if r.id in done]
        if not todo:
            return [], skipped
        ids = self._new_tx_ids(len(todo))
        created = [
            Transaction(
                id=new_id,
                type=r.type,
                date=f"{month}-{min(r.day, last_day):02d}",
                amount=r.amount,
                category=r.category,
                memo=r.memo,
                tags=list(r.tags),
                recurring_id=r.id,
            )
            for r, new_id in zip(todo, ids, strict=True)
        ]
        self.transactions.add_many(created)
        return created, skipped
