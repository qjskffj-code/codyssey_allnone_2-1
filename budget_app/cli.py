"""CLI 계층: 명령어 해석(argparse), 대화형 입력, 화면 출력.

업무 규칙은 services.LedgerService 에 맡기고, 여기서는
'사용자에게 무엇을 묻고 무엇을 보여줄지'만 다룬다.

옵션은 '-limit' 처럼 하이픈 1개로 통일했고, 습관적으로 '--limit' 를 써도
동작하도록 같은 옵션을 두 표기로 등록했다.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date
from pathlib import Path
from typing import Callable, NoReturn, Optional, Sequence, TypeVar

from budget_app import __version__
from budget_app import formatting as fmt
from budget_app import validators as v
from budget_app.decorators import EXIT_OK, EXIT_USAGE, command, print_error
from budget_app.errors import ValidationError
from budget_app.models import SearchFilter
from budget_app.services import LedgerService

T = TypeVar("T")

PROG = "python -m budget_app"
DEFAULT_DATA_DIR = os.environ.get("BUDGET_APP_DATA_DIR", "./data")
DEFAULT_LIST_LIMIT = 10
DEFAULT_TOP = 3
MAX_ATTEMPTS = 5  # 대화형 입력에서 같은 항목을 잘못 입력할 수 있는 최대 횟수


# ====================================================================== 공통 도우미
def opt(name: str) -> tuple[str, str]:
    """'-limit' 와 '--limit' 를 같은 옵션으로 등록하기 위한 이름 쌍."""
    return f"-{name}", f"--{name}"


def positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"정수가 아닙니다: {text!r}") from None
    if value <= 0:
        raise argparse.ArgumentTypeError(f"1 이상의 정수여야 합니다: {value}")
    return value


def open_service(args: argparse.Namespace) -> LedgerService:
    svc = LedgerService(Path(args.data_dir))
    for notice in svc.notices:
        print(f"[안내] {notice}")
    return svc


def ask(prompt: str, parse: Callable[[str], T], *, default: Optional[str] = None) -> T:
    """input() 으로 묻고 parse 로 검증한다. 잘못 입력하면 이유와 힌트를 보여주고 다시 묻는다."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        raw = input(prompt)
        if not raw.strip() and default is not None:
            raw = default
        try:
            return parse(raw)
        except ValidationError as e:
            print_error(e.message, e.hint)
            if attempt < MAX_ATTEMPTS:
                print(f"다시 입력하세요. ({attempt}/{MAX_ATTEMPTS})", file=sys.stderr)
    raise ValidationError(f"{MAX_ATTEMPTS}번 잘못 입력해 작업을 취소했습니다.", "입력 형식을 확인한 뒤 다시 실행하세요.")


def print_transactions(txs: Sequence, empty_message: str) -> None:
    if not txs:
        print(empty_message)
        return
    print(fmt.transactions_table(txs))
    print(f"({len(txs)}건)")


# ====================================================================== 명령 함수
@command
def cmd_add(args: argparse.Namespace) -> int:
    svc = open_service(args)
    today = date.today().isoformat()
    print("거래를 추가합니다. (Ctrl+C: 취소)")
    tx_date = ask(f"날짜(YYYY-MM-DD, 엔터={today}): ", v.parse_date, default=today)
    tx_type = ask("타입(income/expense): ", v.parse_type)
    print(f"  등록된 카테고리: {', '.join(svc.category_names())}")
    category = ask("카테고리: ", svc.require_category)
    amount = ask("금액(양수): ", v.parse_amount)
    memo = ask("메모(선택): ", v.parse_memo)
    tags = ask("태그(쉼표로 구분, 없으면 엔터): ", v.parse_tags)
    tx = svc.add_transaction(type=tx_type, date=tx_date, amount=amount, category=category, memo=memo, tags=tags)
    print(f"[저장 완료] id={tx.id}")
    return EXIT_OK


@command
def cmd_list(args: argparse.Namespace) -> int:
    svc = open_service(args)
    txs = svc.list_recent(args.limit)
    print_transactions(txs, "[안내] 저장된 거래가 없습니다. python -m budget_app add 로 추가하세요.")
    return EXIT_OK


def build_filter(args: argparse.Namespace) -> SearchFilter:
    return SearchFilter(
        date_from=v.parse_date(args.date_from) if args.date_from else None,
        date_to=v.parse_date(args.date_to) if args.date_to else None,
        category=v.normalize_category(args.category) if args.category else None,
        type=v.parse_type(args.type) if args.type else None,
        keyword=args.q or None,
        tag=args.tag.strip() if args.tag else None,
    )


@command
def cmd_search(args: argparse.Namespace) -> int:
    svc = open_service(args)
    txs = svc.search(build_filter(args), args.limit)
    print_transactions(txs, "[안내] 조건에 맞는 거래가 없습니다.")
    return EXIT_OK


@command
def cmd_summary(args: argparse.Namespace) -> int:
    svc = open_service(args)
    month = args.month or date.today().strftime("%Y-%m")
    print(fmt.summary_text(svc.summarize(month, args.top), args.top))
    return EXIT_OK


@command
def cmd_budget_set(args: argparse.Namespace) -> int:
    svc = open_service(args)
    budget, replaced = svc.set_budget(args.month, args.amount)
    note = " (기존 예산을 덮어썼습니다)" if replaced else ""
    print(f"[저장 완료] {budget.month} 예산 {fmt.money(budget.amount)}{note}")
    return EXIT_OK


@command
def cmd_budget_show(args: argparse.Namespace) -> int:
    svc = open_service(args)
    if args.month:
        budget = svc.get_budget(args.month)
        if budget is None:
            print(f"[안내] {args.month} 예산이 설정되어 있지 않습니다.")
        else:
            print(f"{budget.month} 예산: {fmt.money(budget.amount)}")
        return EXIT_OK
    budgets = svc.list_budgets()
    if not budgets:
        print("[안내] 설정된 예산이 없습니다. 예: budget set -month 2024-01 -amount 500000")
        return EXIT_OK
    print(fmt.table(("월", "예산"), [[b.month, fmt.money(b.amount)] for b in budgets], align="lr"))
    return EXIT_OK


@command
def cmd_category_add(args: argparse.Namespace) -> int:
    svc = open_service(args)
    name = args.name if args.name is not None else input("카테고리명: ")
    print(f"[저장 완료] category={svc.add_category(name)}")
    return EXIT_OK


@command
def cmd_category_list(args: argparse.Namespace) -> int:
    svc = open_service(args)
    for name, count in svc.category_usage():
        print(f"- {name}" + (f"  (거래 {count}건)" if count else ""))
    return EXIT_OK


@command
def cmd_category_remove(args: argparse.Namespace) -> int:
    svc = open_service(args)
    name = args.name if args.name is not None else input("삭제할 카테고리명: ")
    moved = svc.remove_category(name, args.replace)
    if moved:
        print(f"[이동 완료] {moved}건의 거래를 '{v.normalize_category(args.replace)}' 카테고리로 옮겼습니다.")
    print(f"[삭제 완료] category={v.normalize_category(name)}")
    return EXIT_OK


@command
def cmd_update(args: argparse.Namespace) -> int:
    svc = open_service(args)
    changes = {
        field: getattr(args, field)
        for field in ("date", "type", "category", "amount", "memo", "tags")
        if getattr(args, field) is not None
    }
    before, after = svc.update_transaction(args.id, changes)
    print(f"[수정 완료] id={after.id}")
    print("수정 전:")
    print(fmt.transaction_detail(before))
    print("수정 후:")
    print(fmt.transaction_detail(after))
    return EXIT_OK


@command
def cmd_delete(args: argparse.Namespace) -> int:
    svc = open_service(args)
    tx = svc.delete_transaction(args.id)
    print(f"[삭제 완료] id={tx.id} ({tx.date} {tx.type} {tx.category} {fmt.money(tx.amount)})")
    return EXIT_OK


@command
def cmd_export(args: argparse.Namespace) -> int:
    if args.month and (args.date_from or args.date_to):
        raise ValidationError("-month 와 -from/-to 는 함께 쓸 수 없습니다.", "둘 중 하나만 지정하세요.")
    if not (args.month or args.date_from or args.date_to):
        raise ValidationError(
            "내보낼 기간이 없습니다. -month 또는 -from/-to 가 필요합니다.",
            "예: export -out export.csv -month 2024-01",
        )
    svc = open_service(args)
    flt = build_filter(args)
    if args.month:
        month = v.parse_month(args.month)
        flt = SearchFilter(**{**flt.__dict__, "date_from": f"{month}-01", "date_to": f"{month}-31"})
    out = Path(args.out)
    count = svc.export_csv(out, flt, force=args.force)
    print(f"[완료] {out} ({count} records)")
    return EXIT_OK


@command
def cmd_import(args: argparse.Namespace) -> int:
    svc = open_service(args)
    result = svc.import_csv(Path(args.source), strict=args.strict)
    for line, reason in result.problems[:20]:
        print(f"  [줄 오류] {line}번째 줄: {reason}")
    if len(result.problems) > 20:
        print(f"  ... 외 {len(result.problems) - 20}건")
    if not result.committed:
        raise ValidationError(
            f"-strict 모드에서 줄 오류 {len(result.problems)}건이 발견되어 가져오기를 전체 취소했습니다. 저장된 거래는 없습니다.",
            "위 줄들을 고친 뒤 다시 실행하거나, 오류 줄만 건너뛰려면 -strict 없이 실행하세요.",
        )
    print(f"[완료] imported={result.imported}, skipped={result.skipped}")
    return EXIT_OK


@command
def cmd_backup(args: argparse.Namespace) -> int:
    svc = open_service(args)
    target, copied = svc.backup()
    print(f"[백업 완료] {target} ({len(copied)}개 파일: {', '.join(copied)})")
    print("[힌트] 되돌리려면 백업 폴더의 파일을 저장 폴더로 복사해 덮어쓰세요.")
    return EXIT_OK


@command
def cmd_recurring_add(args: argparse.Namespace) -> int:
    svc = open_service(args)
    print("매월 반복되는 내역을 등록합니다. (Ctrl+C: 취소)")
    day = ask("매월 며칠(1~31): ", _parse_day)
    tx_type = ask("타입(income/expense): ", v.parse_type)
    print(f"  등록된 카테고리: {', '.join(svc.category_names())}")
    category = ask("카테고리: ", svc.require_category)
    amount = ask("금액(양수): ", v.parse_amount)
    memo = ask("메모(선택): ", v.parse_memo)
    tags = ask("태그(쉼표로 구분, 없으면 엔터): ", v.parse_tags)
    rule = svc.add_rule(day=day, type=tx_type, category=category, amount=amount, memo=memo, tags=",".join(tags))
    print(f"[저장 완료] id={rule.id} (매월 {rule.day}일 {rule.category} {fmt.money(rule.amount)})")
    return EXIT_OK


def _parse_day(text: str) -> int:
    if not text.strip().isdigit() or not 1 <= int(text) <= 31:
        raise ValidationError("1~31 사이 숫자를 입력하세요.", "그 달에 없는 날(예: 2월 31일)은 말일로 생성됩니다.")
    return int(text)


@command
def cmd_recurring_list(args: argparse.Namespace) -> int:
    svc = open_service(args)
    rules = svc.list_rules()
    if not rules:
        print("[안내] 등록된 반복 내역이 없습니다. python -m budget_app recurring add 로 등록하세요.")
        return EXIT_OK
    print(fmt.rules_table(rules))
    return EXIT_OK


@command
def cmd_recurring_remove(args: argparse.Namespace) -> int:
    svc = open_service(args)
    rule = svc.remove_rule(args.id)
    print(f"[삭제 완료] id={rule.id} (이미 생성된 거래는 그대로 남습니다)")
    return EXIT_OK


@command
def cmd_recurring_apply(args: argparse.Namespace) -> int:
    svc = open_service(args)
    created, skipped = svc.apply_rules(args.month)
    if created:
        print(fmt.transactions_table(created))
    for rule in skipped:
        print(f"  [건너뜀] {rule.id}: 이 달에 이미 생성되어 있습니다.")
    print(f"[완료] created={len(created)}, skipped={len(skipped)}")
    return EXIT_OK


# ====================================================================== 파서 구성
class KoreanArgumentParser(argparse.ArgumentParser):
    """argparse 의 사용법 오류도 '[오류] + [힌트]' 형식, 종료 코드 2로 맞춘다."""

    def error(self, message: str) -> NoReturn:
        print_error(f"명령어 사용법이 올바르지 않습니다: {message}", f"{self.prog} -help 로 사용법을 확인하세요.")
        sys.exit(EXIT_USAGE)


def _add_help(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-h", "-help", "--help", action="help", help="사용 방법을 출력하고 종료")


def _common_parent() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(*opt("data-dir"), dest="data_dir", default=DEFAULT_DATA_DIR, metavar="DIR",
                        help=f"저장 폴더 (기본: {DEFAULT_DATA_DIR})")
    common.add_argument(*opt("timing"), dest="timing", action="store_true", help="실행 시간(ms)도 출력")
    return common


def _leaf(subparsers: argparse._SubParsersAction, name: str, func: Callable, help_text: str,
          common: argparse.ArgumentParser, epilog: str = "") -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        name, help=help_text, description=help_text, epilog=epilog, add_help=False,
        parents=[common], allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_help(parser)
    parser.set_defaults(func=func)
    return parser


def _add_filter_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(*opt("from"), dest="date_from", metavar="YYYY-MM-DD", help="시작일(포함)")
    parser.add_argument(*opt("to"), dest="date_to", metavar="YYYY-MM-DD", help="종료일(포함)")
    parser.add_argument(*opt("category"), dest="category", help="카테고리")
    parser.add_argument(*opt("type"), dest="type", metavar="income|expense", help="거래 타입")
    parser.add_argument(*opt("q"), dest="q", metavar="키워드", help="메모에 포함된 키워드(대소문자 무시)")
    parser.add_argument(*opt("tag"), dest="tag", help="태그(정확히 일치)")


def build_parser() -> argparse.ArgumentParser:
    common = _common_parent()
    parser = KoreanArgumentParser(
        prog=PROG, add_help=False, allow_abbrev=False,
        description="나만의 용돈 기입장: 파일(JSONL) 기반 콘솔 가계부",
        epilog="각 명령의 자세한 사용법: python -m budget_app <command> -help",
    )
    _add_help(parser)
    parser.add_argument(*opt("version"), action="version", version=f"budget_app {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>", required=True)

    _leaf(sub, "add", cmd_add, "거래 추가 (대화형 입력)", common)

    p = _leaf(sub, "list", cmd_list, "거래 목록 (최신순)", common)
    p.add_argument(*opt("limit"), dest="limit", type=positive_int, default=DEFAULT_LIST_LIMIT, metavar="N",
                   help=f"출력할 최대 건수 (기본: {DEFAULT_LIST_LIMIT})")

    p = _leaf(sub, "search", cmd_search, "조건 검색 (최신순)", common,
              epilog="예: search -from 2024-01-01 -to 2024-01-31 -type expense -q 점심")
    _add_filter_options(p)
    p.add_argument(*opt("limit"), dest="limit", type=positive_int, default=None, metavar="N",
                   help="출력할 최대 건수 (기본: 전부)")

    p = _leaf(sub, "summary", cmd_summary, "월별 요약 (수입/지출/잔액/예산/지출 TOP N)", common)
    p.add_argument(*opt("month"), dest="month", metavar="YYYY-MM", help="요약할 월 (기본: 이번 달)")
    p.add_argument(*opt("top"), dest="top", type=positive_int, default=DEFAULT_TOP, metavar="N",
                   help=f"카테고리별 지출 상위 N개 (기본: {DEFAULT_TOP})")

    budget = sub.add_parser("budget", help="월 예산 설정/조회", add_help=False, allow_abbrev=False)
    _add_help(budget)
    budget_sub = budget.add_subparsers(dest="budget_command", metavar="<set|show>", required=True)
    p = _leaf(budget_sub, "set", cmd_budget_set, "월 예산 저장 (있으면 덮어쓰기)", common)
    p.add_argument(*opt("month"), dest="month", required=True, metavar="YYYY-MM")
    p.add_argument(*opt("amount"), dest="amount", required=True, metavar="금액")
    p = _leaf(budget_sub, "show", cmd_budget_show, "예산 조회 (월 생략 시 전체)", common)
    p.add_argument(*opt("month"), dest="month", metavar="YYYY-MM")

    category = sub.add_parser("category", help="카테고리 관리", add_help=False, allow_abbrev=False)
    _add_help(category)
    cat_sub = category.add_subparsers(dest="category_command", metavar="<add|list|remove>", required=True)
    p = _leaf(cat_sub, "add", cmd_category_add, "카테고리 추가 (-name 생략 시 대화형)", common)
    p.add_argument(*opt("name"), dest="name")
    _leaf(cat_sub, "list", cmd_category_list, "카테고리 목록 (사용 중인 거래 수 포함)", common)
    p = _leaf(cat_sub, "remove", cmd_category_remove, "카테고리 삭제", common,
              epilog="사용 중인 카테고리는 삭제가 막히며, -replace 로 대체 카테고리를 주면 거래를 옮긴 뒤 삭제합니다.")
    p.add_argument(*opt("name"), dest="name")
    p.add_argument(*opt("replace"), dest="replace", metavar="대체카테고리")

    p = _leaf(sub, "update", cmd_update, "거래 수정 (옵션 방식: 바꿀 항목만 지정)", common,
              epilog='예: update -id TX-000012 -amount 18000 -memo "저녁"\n'
                     '    메모/태그를 지우려면 빈 값: -memo "" -tags ""')
    p.add_argument(*opt("id"), dest="id", required=True)
    p.add_argument(*opt("date"), dest="date", metavar="YYYY-MM-DD")
    p.add_argument(*opt("type"), dest="type", metavar="income|expense")
    p.add_argument(*opt("category"), dest="category")
    p.add_argument(*opt("amount"), dest="amount", metavar="금액")
    p.add_argument(*opt("memo"), dest="memo")
    p.add_argument(*opt("tags"), dest="tags", metavar="태그1,태그2")

    p = _leaf(sub, "delete", cmd_delete, "거래 삭제", common)
    p.add_argument(*opt("id"), dest="id", required=True)

    p = _leaf(sub, "export", cmd_export, "조건에 맞는 거래를 CSV로 내보내기", common,
              epilog="기간(-month 또는 -from/-to)은 필수입니다.\n예: export -out export.csv -month 2024-01")
    p.add_argument(*opt("out"), dest="out", required=True, metavar="파일.csv")
    p.add_argument(*opt("month"), dest="month", metavar="YYYY-MM")
    _add_filter_options(p)
    p.add_argument(*opt("force"), dest="force", action="store_true", help="같은 이름의 파일이 있으면 덮어쓰기")

    p = _leaf(sub, "import", cmd_import, "CSV 파일의 거래를 일괄 등록", common,
              epilog="치명적 오류(인코딩, 헤더, 깨진 따옴표)는 전체 취소, 줄 오류는 건너뛰고 보고합니다.\n"
                     "-strict 를 주면 줄 오류가 1건이라도 있을 때 전체 취소합니다.")
    p.add_argument(*opt("from"), dest="source", required=True, metavar="파일.csv")
    p.add_argument(*opt("strict"), dest="strict", action="store_true",
                   help="줄 오류가 하나라도 있으면 아무것도 저장하지 않음")

    _leaf(sub, "backup", cmd_backup, "저장 파일 전체를 타임스탬프 폴더로 백업 (보너스)", common)

    rec = sub.add_parser("recurring", help="반복 내역 관리 (보너스)", add_help=False, allow_abbrev=False)
    _add_help(rec)
    rec_sub = rec.add_subparsers(dest="recurring_command", metavar="<add|list|remove|apply>", required=True)
    _leaf(rec_sub, "add", cmd_recurring_add, "반복 내역 등록 (대화형)", common)
    _leaf(rec_sub, "list", cmd_recurring_list, "반복 내역 목록", common)
    p = _leaf(rec_sub, "remove", cmd_recurring_remove, "반복 내역 삭제", common)
    p.add_argument(*opt("id"), dest="id", required=True)
    p = _leaf(rec_sub, "apply", cmd_recurring_apply, "지정한 월에 반복 내역을 거래로 생성 (중복 생성 안 함)", common)
    p.add_argument(*opt("month"), dest="month", required=True, metavar="YYYY-MM")

    return parser


def setup_logging(data_dir: Path) -> None:
    """실행 로그를 <data-dir>/app.log 에 남긴다. 폴더를 만들 수 없으면 로그만 생략한다."""
    logger = logging.getLogger("budget_app")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.FileHandler(data_dir / "app.log", encoding="utf-8", delay=True)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    except OSError:
        handler = logging.NullHandler()
    logger.addHandler(handler)


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # 콘솔이 못 그리는 글자가 있어도 죽지 않게
    parser = build_parser()
    args = parser.parse_args(argv)
    args.command_name = " ".join(
        x for x in (args.command, getattr(args, "budget_command", None),
                    getattr(args, "category_command", None), getattr(args, "recurring_command", None)) if x
    )
    setup_logging(Path(args.data_dir))
    try:
        return args.func(args)
    finally:
        for handler in logging.getLogger("budget_app").handlers:
            handler.close()
