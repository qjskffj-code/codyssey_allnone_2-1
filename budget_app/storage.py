"""저장소 계층: 파일 입출력만 담당한다 (JSONL 형식).

- JsonlFile      : JSONL 파일 1개를 줄 단위로 스트리밍 읽기 / 추가 / 원자적 재작성
- *Repository/Store : 파일 1개씩을 맡아 dict ↔ 모델 객체 변환

규칙
1) 읽기는 항상 제너레이터(yield)로 한 줄씩 처리한다. 파일 전체를 list 로 올리지 않는다.
2) 수정/삭제는 '임시 파일에 전부 쓰기 → fsync → os.replace 로 교체' 방식이다.
   쓰는 도중 프로그램이 죽어도 원본 파일은 그대로 남는다(원자성).
3) 손상된 줄을 만나면 조용히 건너뛰지 않고 줄 번호와 함께 오류를 낸다.
   건너뛴 채로 재작성하면 그 줄이 영구히 사라지기 때문이다.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Optional, TypeVar

from budget_app.errors import AppError, DataFileError
from budget_app.models import Budget, Category, RecurringRule, Transaction

T = TypeVar("T")

TRANSACTIONS_FILE = "transactions.jsonl"
CATEGORIES_FILE = "categories.jsonl"
BUDGETS_FILE = "budgets.jsonl"
RECURRING_FILE = "recurring.jsonl"
META_FILE = "meta.json"
DATA_FILES = (TRANSACTIONS_FILE, CATEGORIES_FILE, BUDGETS_FILE, RECURRING_FILE, META_FILE)


def atomic_write_text(path: Path, write: Callable[[Any], None], newline: str | None = None) -> None:
    """임시 파일에 내용을 쓴 뒤 os.replace 로 한 번에 교체한다.

    write(f) 콜백이 예외를 내면 임시 파일만 지우고 원본은 건드리지 않는다.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as f:
            write(f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)  # 같은 폴더 안 rename → 원자적 교체
    except BaseException:
        try:
            os.remove(tmp_name)
        except FileNotFoundError:
            pass
        raise


class JsonlFile:
    """JSONL(JSON Lines) 파일 1개. 한 줄 = JSON 객체 1개."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def ensure(self) -> bool:
        """파일이 없으면 빈 파일을 만든다. 새로 만들었으면 True."""
        if self.path.exists():
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch()
        return True

    def iter_records(self) -> Iterator[tuple[int, dict[str, Any]]]:
        """(줄 번호, dict)를 한 줄씩 yield 한다. 메모리에는 항상 한 줄만 있다."""
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as f:
            for lineno, line in enumerate(f, start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    raise self.corrupted(lineno, "JSON 형식이 아닙니다") from None
                if not isinstance(record, dict):
                    raise self.corrupted(lineno, "JSON 객체({...})가 아닙니다")
                yield lineno, record

    def iter_models(self, parse: Callable[[dict[str, Any]], T]) -> Iterator[T]:
        """iter_records 결과를 모델 객체로 바꿔 yield 한다."""
        for lineno, record in self.iter_records():
            try:
                yield parse(record)
            except (KeyError, TypeError, ValueError, AppError) as e:
                reason = e.message if isinstance(e, AppError) else f"필드 오류 ({type(e).__name__}: {e})"
                raise self.corrupted(lineno, reason) from None

    def append(self, records: Iterable[dict[str, Any]]) -> int:
        """파일 끝에 레코드를 추가한다. 추가한 개수를 돌려준다."""
        lines = [json.dumps(r, ensure_ascii=False) + "\n" for r in records]
        if not lines:
            return 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.writelines(lines)
            f.flush()
            os.fsync(f.fileno())
        return len(lines)

    def rewrite(self, records: Iterable[dict[str, Any]]) -> None:
        """레코드 전체로 파일을 원자적으로 다시 쓴다.

        records 에는 '같은 파일을 읽는 제너레이터'를 넘겨도 된다.
        새 내용은 임시 파일에 쓰고, 다 쓴 뒤에야 원본과 교체하기 때문이다.
        """

        def write(f: Any) -> None:
            for record in records:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

        atomic_write_text(self.path, write, newline="\n")

    def corrupted(self, lineno: int, reason: str) -> DataFileError:
        return DataFileError(
            f"저장 파일이 손상되었습니다: {self.path} {lineno}번째 줄 ({reason})",
            "해당 줄을 직접 고치거나 지우세요. backups 폴더의 백업 파일로 되돌릴 수도 있습니다.",
        )


class TransactionRepository:
    """transactions.jsonl 담당."""

    def __init__(self, file: JsonlFile) -> None:
        self.file = file

    def iter_all(self) -> Iterator[Transaction]:
        yield from self.file.iter_models(Transaction.from_dict)

    def add_many(self, txs: Iterable[Transaction]) -> int:
        return self.file.append(tx.to_dict() for tx in txs)

    def get(self, tx_id: str) -> Optional[Transaction]:
        for tx in self.iter_all():
            if tx.id == tx_id:
                return tx
        return None

    def replace(self, updated: Transaction) -> bool:
        """같은 id 거래를 updated 로 교체한다. 없으면 파일을 건드리지 않고 False."""
        if self.get(updated.id) is None:
            return False
        self.file.rewrite((updated if tx.id == updated.id else tx).to_dict() for tx in self.iter_all())
        return True

    def delete(self, tx_id: str) -> Optional[Transaction]:
        """삭제한 거래를 돌려준다. 없으면 None (파일은 그대로)."""
        target = self.get(tx_id)
        if target is None:
            return None
        self.file.rewrite(tx.to_dict() for tx in self.iter_all() if tx.id != tx_id)
        return target

    def count_by_category(self, category: str) -> int:
        return sum(1 for tx in self.iter_all() if tx.category == category)

    def rename_category(self, old: str, new: str) -> int:
        """old 카테고리를 쓰는 거래를 모두 new 로 바꾼다. 바꾼 개수를 돌려준다."""
        count = self.count_by_category(old)
        if count:

            def changed() -> Iterator[dict[str, Any]]:
                for tx in self.iter_all():
                    if tx.category == old:
                        tx.category = new
                    yield tx.to_dict()

            self.file.rewrite(changed())
        return count


class CategoryStore:
    """categories.jsonl 담당."""

    def __init__(self, file: JsonlFile) -> None:
        self.file = file

    def iter_all(self) -> Iterator[Category]:
        yield from self.file.iter_models(Category.from_dict)

    def names(self) -> list[str]:
        # 카테고리는 수십 개 수준이라 목록으로 돌려줘도 부담이 없다.
        return [c.name for c in self.iter_all()]

    def exists(self, name: str) -> bool:
        return any(c.name == name for c in self.iter_all())

    def add(self, name: str) -> None:
        self.file.append([Category(name).to_dict()])

    def add_many(self, names: Iterable[str]) -> int:
        return self.file.append(Category(n).to_dict() for n in names)

    def remove(self, name: str) -> None:
        self.file.rewrite(c.to_dict() for c in self.iter_all() if c.name != name)


class BudgetStore:
    """budgets.jsonl 담당. 월(YYYY-MM)마다 예산 1개."""

    def __init__(self, file: JsonlFile) -> None:
        self.file = file

    def iter_all(self) -> Iterator[Budget]:
        yield from self.file.iter_models(Budget.from_dict)

    def get(self, month: str) -> Optional[Budget]:
        found: Optional[Budget] = None
        for b in self.iter_all():
            if b.month == month:
                found = b  # 혹시 중복이 있으면 마지막 값을 사용
        return found

    def set(self, budget: Budget) -> bool:
        """예산 저장(있으면 덮어쓰기). 기존 값을 바꿨으면 True."""
        if self.get(budget.month) is None:
            self.file.append([budget.to_dict()])
            return False

        def merged() -> Iterator[dict[str, Any]]:
            for b in self.iter_all():
                if b.month != budget.month:
                    yield b.to_dict()
            yield budget.to_dict()

        self.file.rewrite(merged())
        return True


class RecurringStore:
    """recurring.jsonl 담당 (보너스: 반복 내역)."""

    def __init__(self, file: JsonlFile) -> None:
        self.file = file

    def iter_all(self) -> Iterator[RecurringRule]:
        yield from self.file.iter_models(RecurringRule.from_dict)

    def get(self, rule_id: str) -> Optional[RecurringRule]:
        return next((r for r in self.iter_all() if r.id == rule_id), None)

    def add(self, rule: RecurringRule) -> None:
        self.file.append([rule.to_dict()])

    def remove(self, rule_id: str) -> None:
        self.file.rewrite(r.to_dict() for r in self.iter_all() if r.id != rule_id)

    def count_by_category(self, category: str) -> int:
        return sum(1 for r in self.iter_all() if r.category == category)

    def rename_category(self, old: str, new: str) -> int:
        count = self.count_by_category(old)
        if count:
            self.file.rewrite(
                (replace(r, category=new) if r.category == old else r).to_dict()
                for r in self.iter_all()
            )
        return count


class SequenceStore:
    """meta.json: id 발급용 일련번호. 삭제된 id 가 다시 쓰이지 않게 마지막 번호를 기억한다."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _load(self) -> dict[str, int]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            raise DataFileError(
                f"저장 파일이 손상되었습니다: {self.path}",
                "파일을 지우면 다음 실행 때 거래 목록을 보고 번호를 다시 계산합니다.",
            ) from None
        if not isinstance(data, dict):
            raise DataFileError(f"저장 파일 형식이 잘못되었습니다: {self.path}", "파일을 지우고 다시 실행하세요.")
        return {k: int(val) for k, val in data.items()}

    def reserve(self, key: str, at_least: Callable[[], int], count: int = 1) -> int:
        """key 의 번호를 count 개 예약하고, 그중 첫 번호를 돌려준다.

        meta.json 이 없거나 key 가 없으면 at_least() (기존 데이터의 최대 번호)부터 이어 간다.
        """
        data = self._load()
        current = data[key] if key in data else at_least()
        data[key] = current + count
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        atomic_write_text(self.path, lambda f: f.write(text))
        return current + 1
