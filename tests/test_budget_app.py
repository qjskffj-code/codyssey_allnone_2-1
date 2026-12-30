"""자동 테스트 (표준 라이브러리 unittest).

실행: python -m unittest discover -s tests -v
각 테스트는 임시 폴더를 저장 폴더로 쓰므로 실제 data 폴더를 건드리지 않는다.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from budget_app.cli import main
from budget_app.errors import DataFileError, ImportAbortedError, ValidationError
from budget_app.models import SearchFilter
from budget_app.services import LedgerService


def run_cli(*argv: str, inputs: list[str] | None = None) -> tuple[int, str, str]:
    """CLI 를 실행하고 (종료 코드, 표준 출력, 표준 오류)를 돌려준다."""
    out, err = io.StringIO(), io.StringIO()
    feed = iter(inputs or [])
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
            mock.patch("builtins.input", lambda prompt="": next(feed)):
        try:
            code = main(list(argv))
        except SystemExit as e:  # argparse 의 -help / 사용법 오류
            code = int(e.code or 0)
    return code, out.getvalue(), err.getvalue()


class BaseCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name) / "data"
        self.svc = LedgerService(self.dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def cli(self, *argv: str, inputs: list[str] | None = None) -> tuple[int, str, str]:
        return run_cli(*argv, "-data-dir", str(self.dir), inputs=inputs)

    def add(self, date: str, type_: str, category: str, amount: int, memo: str = "", tags: str = ""):
        return self.svc.add_transaction(type=type_, date=date, amount=amount, category=category, memo=memo, tags=tags)


class InitTest(BaseCase):
    def test_creates_three_or_more_files_and_default_categories(self) -> None:
        for name in ("transactions.jsonl", "categories.jsonl", "budgets.jsonl"):
            self.assertTrue((self.dir / name).exists(), name)
        self.assertIn("food", self.svc.category_names())


class AddListTest(BaseCase):
    def test_add_interactive_with_retry(self) -> None:
        code, out, err = self.cli("add", inputs=["2024-13-40", "2024-01-15", "expense", "nope", "food",
                                                 "-3", "15000", "점심", "meal"])
        self.assertEqual(code, 0)
        self.assertIn("[저장 완료] id=TX-000001", out)
        self.assertIn("[오류]", err)
        tx = self.svc.get_transaction("TX-000001")
        self.assertEqual((tx.amount, tx.category, tx.tags), (15000, "food", ["meal"]))

    def test_list_latest_first_with_limit(self) -> None:
        self.add("2024-01-12", "expense", "transport", 20000)
        self.add("2024-01-15", "expense", "food", 15000)
        self.add("2024-01-14", "income", "salary", 3000000)
        ids = [t.id for t in self.svc.list_recent(2)]
        self.assertEqual(ids, ["TX-000002", "TX-000003"])

    def test_ids_are_not_reused_after_delete(self) -> None:
        self.add("2024-01-01", "expense", "food", 1000)
        second = self.add("2024-01-02", "expense", "food", 1000)
        self.svc.delete_transaction(second.id)
        third = self.add("2024-01-03", "expense", "food", 1000)
        self.assertEqual(third.id, "TX-000003")

    def test_iter_all_is_generator(self) -> None:
        import types
        self.assertIsInstance(self.svc.transactions.iter_all(), types.GeneratorType)


class SearchSummaryTest(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.add("2024-01-03", "income", "allowance", 300000, "용돈")
        self.add("2024-01-05", "expense", "food", 45000, "점심 모임", "meal,friend")
        self.add("2024-01-20", "expense", "rent", 150000, "월세")
        self.add("2024-02-01", "expense", "food", 5000, "점심")

    def test_search_conditions(self) -> None:
        r = self.svc.search(SearchFilter(date_from="2024-01-01", date_to="2024-01-31", type="expense"))
        self.assertEqual([t.category for t in r], ["rent", "food"])
        r = self.svc.search(SearchFilter(keyword="점심"))
        self.assertEqual([t.date for t in r], ["2024-02-01", "2024-01-05"])
        r = self.svc.search(SearchFilter(tag="FRIEND"))
        self.assertEqual(len(r), 1)

    def test_summary_with_budget(self) -> None:
        self.svc.set_budget("2024-01", 150000)
        s = self.svc.summarize("2024-01", 2)
        self.assertEqual((s.income, s.expense, s.balance), (300000, 195000, 105000))
        self.assertEqual(s.top_categories, [("rent", 150000), ("food", 45000)])
        self.assertAlmostEqual(s.usage_rate, 130.0)
        self.assertEqual(s.over_budget, 45000)
        code, out, _ = self.cli("summary", "-month", "2024-01")
        self.assertEqual(code, 0)
        self.assertIn("[경고]", out)

    def test_summary_empty_month(self) -> None:
        code, out, _ = self.cli("summary", "-month", "2030-01")
        self.assertEqual(code, 0)
        self.assertIn("데이터 없음", out)

    def test_budget_is_persisted_and_overwritten(self) -> None:
        self.svc.set_budget("2024-01", 100)
        self.svc.set_budget("2024-01", 200)
        lines = (self.dir / "budgets.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(LedgerService(self.dir).get_budget("2024-01").amount, 200)


class UpdateDeleteTest(BaseCase):
    def test_update_and_not_found(self) -> None:
        tx = self.add("2024-01-05", "expense", "food", 1000, "메모", "a")
        before, after = self.svc.update_transaction(tx.id, {"amount": "2000", "memo": "", "tags": ""})
        self.assertEqual((after.amount, after.memo, after.tags), (2000, "", []))
        code, _, err = self.cli("update", "-id", "TX-999999", "-amount", "1")
        self.assertEqual(code, 1)
        self.assertIn("없는 거래 id", err)

    def test_delete_and_not_found(self) -> None:
        tx = self.add("2024-01-05", "expense", "food", 1000)
        code, out, _ = self.cli("delete", "-id", tx.id)
        self.assertEqual(code, 0)
        code, _, err = self.cli("delete", "--id", tx.id)
        self.assertEqual(code, 1)
        self.assertIn("없는 거래 id", err)

    def test_failed_rewrite_keeps_original_file(self) -> None:
        tx = self.add("2024-01-05", "expense", "food", 1000)
        path = self.dir / "transactions.jsonl"
        original = path.read_bytes()
        with mock.patch("budget_app.storage.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.svc.delete_transaction(tx.id)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual([p.name for p in self.dir.glob("*.tmp")], [])


class CategoryTest(BaseCase):
    def test_remove_in_use_is_blocked_then_replaced(self) -> None:
        self.add("2024-01-05", "expense", "food", 1000)
        code, _, err = self.cli("category", "remove", "-name", "food")
        self.assertEqual(code, 1)
        self.assertIn("-replace", err)
        code, out, _ = self.cli("category", "remove", "-name", "food", "-replace", "etc")
        self.assertEqual(code, 0)
        self.assertEqual(self.svc.get_transaction("TX-000001").category, "etc")
        self.assertNotIn("food", self.svc.category_names())

    def test_add_duplicate(self) -> None:
        self.assertEqual(self.cli("category", "add", inputs=["Hobby"])[0], 0)
        self.assertEqual(self.cli("category", "add", "-name", "hobby")[0], 1)


class CsvTest(BaseCase):
    def test_export_requires_period_and_roundtrip(self) -> None:
        self.add("2024-01-05", "expense", "food", 1000, "점심, 김밥", "meal,friend")
        self.add("2024-02-05", "expense", "food", 2000)
        out = Path(self._tmp.name) / "out.csv"
        self.assertEqual(self.cli("export", "-out", str(out))[0], 1)
        code, stdout, _ = self.cli("export", "-out", str(out), "-month", "2024-01")
        self.assertEqual(code, 0)
        self.assertIn("(1 records)", stdout)

        other = Path(self._tmp.name) / "other"
        code, stdout, _ = run_cli("import", "-from", str(out), "-data-dir", str(other))
        self.assertIn("imported=1, skipped=0", stdout)
        tx = LedgerService(other).get_transaction("TX-000001")
        self.assertEqual((tx.memo, tx.tags), ("점심, 김밥", ["meal", "friend"]))

    def test_import_skips_invalid_rows(self) -> None:
        src = Path(self._tmp.name) / "in.csv"
        src.write_text("date,type,category,amount,memo,tags\n"
                       "2024-01-01,income,salary,100,,\n"
                       "2024-01-02,expense,food,-1,,\n"
                       "2024-01-03,expense,nope,1,,\n", encoding="utf-8")
        result = self.svc.import_csv(src)
        self.assertEqual((result.imported, result.skipped), (1, 2))


class ImportRollbackTest(BaseCase):
    """평가 #16 보완: 깨진 CSV는 전체 취소(롤백), 줄 오류는 정책에 따라 처리."""

    HEADER = "date,type,category,amount,memo,tags\n"

    def setUp(self) -> None:
        super().setUp()
        self.add("2024-01-01", "income", "salary", 100)
        self.tx_file = self.dir / "transactions.jsonl"
        self.original = self.tx_file.read_bytes()

    def write_csv(self, body: str, encoding: str = "utf-8") -> Path:
        path = Path(self._tmp.name) / "in.csv"
        path.write_text(self.HEADER + body, encoding=encoding)
        return path

    def assert_unchanged(self) -> None:
        self.assertEqual(self.tx_file.read_bytes(), self.original)
        self.assertEqual(list(self.dir.glob("*.tmp")), [])

    def test_broken_quote_after_valid_rows_rolls_back(self) -> None:
        src = self.write_csv('2024-03-01,expense,food,1000,ok,\n'
                             '2024-03-02,expense,food,2000,"닫히지 않은 따옴표,\n'
                             '2024-03-03,expense,food,3000,ok,\n')
        with self.assertRaises(ImportAbortedError):
            self.svc.import_csv(src)
        self.assert_unchanged()

    def test_non_utf8_rolls_back(self) -> None:
        src = self.write_csv("2024-03-01,expense,food,1000,가나다,\n", encoding="cp949")
        code, _, err = self.cli("import", "-from", str(src))
        self.assertEqual(code, 1)
        self.assertIn("전체 취소", err)
        self.assert_unchanged()

    def test_strict_mode_cancels_all_on_row_error(self) -> None:
        src = self.write_csv("2024-03-01,expense,food,1000,,\n2024-03-02,expense,food,-5,,\n")
        result = self.svc.import_csv(src, strict=True)
        self.assertFalse(result.committed)
        self.assertEqual((result.imported, result.skipped), (0, 1))
        self.assert_unchanged()
        code, out, err = self.cli("import", "-from", str(src), "-strict")
        self.assertEqual(code, 1)
        self.assertIn("3번째 줄", out)
        self.assert_unchanged()

    def test_write_failure_keeps_original(self) -> None:
        src = self.write_csv("2024-03-01,expense,food,1000,,\n")
        with mock.patch("budget_app.storage.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.svc.import_csv(src)
        self.assert_unchanged()

    def test_column_count_mismatch_is_row_error(self) -> None:
        src = self.write_csv("2024-03-01,expense,food,1000,a,b,c\n"
                             "2024-03-02,expense,food\n"
                             "2024-03-03,expense,food,3000,,\n")
        result = self.svc.import_csv(src)
        self.assertTrue(result.committed)
        self.assertEqual((result.imported, result.skipped), (1, 2))
        self.assertEqual(len(self.tx_file.read_text(encoding="utf-8").splitlines()), 2)


class RobustnessTest(BaseCase):
    def test_corrupted_line_reports_line_number(self) -> None:
        self.add("2024-01-05", "expense", "food", 1000)
        with (self.dir / "transactions.jsonl").open("a", encoding="utf-8") as f:
            f.write("{oops\n")
        with self.assertRaises(DataFileError) as ctx:
            list(self.svc.transactions.iter_all())
        self.assertIn("2번째 줄", ctx.exception.message)
        code, _, err = self.cli("list")
        self.assertEqual(code, 3)
        self.assertNotIn("Traceback", err)

    def test_help_and_usage_errors(self) -> None:
        for argv in (["-help"], ["list", "-help"], ["category", "remove", "--help"]):
            self.assertEqual(run_cli(*argv)[0], 0, argv)
        code, _, err = self.cli("list", "-limit", "abc")
        self.assertEqual(code, 2)
        self.assertIn("[힌트]", err)

    def test_validators(self) -> None:
        from budget_app import validators as v
        self.assertEqual(v.parse_amount("15,000원"), 15000)
        self.assertEqual(v.parse_type("지출"), "expense")
        self.assertEqual(v.parse_tags(" a, b ,a,"), ["a", "b"])
        for bad in ("0", "-1", "1.5", "abc"):
            with self.assertRaises(ValidationError):
                v.parse_amount(bad)
        with self.assertRaises(ValidationError):
            v.parse_date("2024-02-30")


class BonusTest(BaseCase):
    def test_recurring_apply_is_idempotent_and_clamps_day(self) -> None:
        self.svc.add_rule(day=31, type="expense", category="rent", amount=500000, memo="월세")
        created, _ = self.svc.apply_rules("2024-02")
        self.assertEqual(created[0].date, "2024-02-29")
        created, skipped = self.svc.apply_rules("2024-02")
        self.assertEqual((len(created), len(skipped)), (0, 1))

    def test_backup_copies_files(self) -> None:
        target, copied = self.svc.backup()
        self.assertIn("transactions.jsonl", copied)
        self.assertTrue((target / "categories.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
