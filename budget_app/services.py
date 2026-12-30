"""서비스 계층: 가계부의 업무 규칙.

CLI(입출력 화면)와 저장소(파일)를 모른 채로도 테스트할 수 있도록,
'무엇을 검사하고 어떤 순서로 저장하는가'만 여기에 둔다.
예) 카테고리 존재 확인, id 발급, 월별 집계, 예산 사용률, 사용 중 카테고리 삭제 정책
"""

from __future__ import annotations

import calendar
import csv
import heapq
import json
import re
import shutil
import tempfile
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Optional

from budget_app import validators as v
from budget_app.errors import (
    ConflictError,
    DataFileError,
    ImportAbortedError,
    NotFoundError,
    ValidationError,
)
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

    def import_csv(self, src: Path, strict: bool = False) -> ImportResult:
        """CSV 거래를 일괄 등록한다. '전부 반영' 또는 '하나도 반영 안 함' 둘 중 하나만 일어난다.

        [오류 구분]
        - 치명적 오류 (파일 없음, UTF-8 아님, 필수 헤더 없음, 따옴표가 깨진 CSV 구조 오류, 저장 실패)
          → 가져오기 전체 취소. transactions.jsonl 은 한 글자도 바뀌지 않는다(롤백).
        - 줄 오류 (날짜·금액·타입 형식, 미등록 카테고리, 필수 값 비어 있음, 컬럼 수 불일치)
          → 기본: 그 줄만 건너뛰고 줄 번호·사유를 보고한 뒤 나머지를 반영.
          → strict=True: 줄 오류가 1건이라도 있으면 전체 취소.

        [처리 순서]
        1단계(검증): 파일 끝까지 읽으며 통과한 줄만 임시 파일에 모은다. 거래 파일은 건드리지 않는다.
        2단계(반영): 1단계가 끝까지 성공했을 때만 '기존 거래 + 새 거래'를 임시 파일에 쓰고
                     os.replace 로 한 번에 교체한다. 중간에 실패해도 원본은 그대로다.
        """
        if not src.exists():
            raise NotFoundError(f"가져올 파일이 없습니다: {src}", "경로를 확인하세요. 예: -from import.csv")
        if src.is_dir():
            raise ValidationError(f"가져올 경로가 폴더입니다: {src}", "CSV 파일 경로를 지정하세요.")
        result = ImportResult()
        categories = self.category_names()

        # 검증을 통과한 거래를 메모리 대신 임시 파일에 모은다 (대용량 CSV 대비). 끝나면 자동 삭제.
        with tempfile.TemporaryFile("w+", encoding="utf-8", dir=self.data_dir) as staging:
            # ---------------- 1단계: 검증
            try:
                with src.open("r", encoding="utf-8-sig", newline="") as f:  # utf-8-sig: 엑셀 BOM 허용
                    reader = csv.DictReader(f, strict=True)  # strict: 따옴표가 깨지면 csv.Error
                    header = [h.strip() for h in (reader.fieldnames or [])]
                    missing = [c for c in CSV_REQUIRED if c not in header]
                    if missing:
                        raise ImportAbortedError(
                            f"CSV 헤더에 필수 컬럼이 없습니다: {', '.join(missing)}",
                            "첫 줄은 date,type,category,amount,memo,tags 형식이어야 합니다 (README 참고).",
                        )
                    reader.fieldnames = header
                    for row in reader:
                        try:
                            tx = self._parse_import_row(row, header, categories)
                        except ValidationError as e:
                            result.skipped += 1
                            result.problems.append((reader.line_num, e.message))
                            continue
                        staging.write(json.dumps(tx.to_dict(), ensure_ascii=False) + "\n")
                        result.imported += 1
            except UnicodeDecodeError:
                raise ImportAbortedError(
                    f"CSV 파일을 UTF-8로 읽을 수 없습니다: {src}",
                    "엑셀에서 'CSV UTF-8(쉼표로 분리)' 형식으로 다시 저장하세요.",
                ) from None
            except csv.Error as e:
                raise ImportAbortedError(
                    f"CSV 구조가 깨져 있습니다 ({reader.line_num}번째 줄 근처: {e})",
                    "따옴표(\")가 짝이 맞는지, 메모에 쉼표가 있으면 따옴표로 감쌌는지 확인하세요.",
                ) from None

            if strict and result.problems:
                result.imported = 0
                result.committed = False
                return result  # 줄 오류가 있어 전체 취소 (CLI 가 사유를 출력)
            if result.imported == 0:
                result.committed = True
                return result

            # ---------------- 2단계: 한 번에 반영
            ids = self._new_tx_ids(result.imported)
            staging.seek(0)

            def merged() -> Iterator[dict[str, Any]]:
                for _, record in self.transactions.file.iter_records():  # 기존 거래 그대로
                    yield record
                for line, new_id in zip(staging, ids, strict=True):  # 새 거래에 id 부여
                    yield {**json.loads(line), "id": new_id}

            self.transactions.file.rewrite(merged())
            result.committed = True
        return result

    def _parse_import_row(self, row: dict[Any, Any], header: list[str], categories: list[str]) -> Transaction:
        """CSV 한 줄을 검증해 Transaction 으로 만든다. 문제가 있으면 ValidationError (= 줄 오류)."""
        if None in row:  # DictReader: 헤더보다 값이 많으면 남는 값을 None 키에 담는다
            raise ValidationError(f"값이 헤더보다 많습니다 (헤더 {len(header)}개)")
        if any(row.get(col) is None for col in header):  # 값이 모자라면 None 이 채워진다
            raise ValidationError(f"값이 헤더보다 적습니다 (헤더 {len(header)}개)")
        values = {k: (row.get(k) or "").strip() for k in CSV_COLUMNS}
        for col in CSV_REQUIRED:
            if not values[col]:
                raise ValidationError(f"{col} 값이 비어 있습니다")
        return self.build_transaction("TX-PENDING", categories=categories, **values)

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
