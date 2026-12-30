"""출력 포맷터 (보너스: 외부 라이브러리 없는 테이블 정렬).

한글은 터미널에서 영문보다 2칸을 차지하므로, len() 대신 화면 폭(display width)으로
칸을 맞춘다. 화면 문구를 바꾸고 싶으면 이 파일만 고치면 된다.
"""

from __future__ import annotations

import unicodedata
from typing import Sequence

from budget_app.models import MonthlySummary, RecurringRule, Transaction

TX_HEADERS = ("ID", "날짜", "타입", "카테고리", "금액", "메모", "태그")
TX_ALIGN = "llllrll"  # 금액(5번째 칸)만 오른쪽 정렬


def display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def pad(text: str, width: int, align: str = "l") -> str:
    gap = max(0, width - display_width(text))
    return (" " * gap + text) if align == "r" else (text + " " * gap)


def truncate(text: str, max_width: int) -> str:
    if display_width(text) <= max_width:
        return text
    out = ""
    for ch in text:
        if display_width(out + ch) > max_width - 2:
            break
        out += ch
    return out + ".."


def money(amount: int) -> str:
    return f"{amount:,}원"


def table(headers: Sequence[str], rows: Sequence[Sequence[str]], align: str = "") -> str:
    """헤더 + 구분선 + 행으로 된 정렬 테이블 문자열."""
    widths = [display_width(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], display_width(cell))
    aligns = [align[i] if i < len(align) else "l" for i in range(len(headers))]

    def line(cells: Sequence[str]) -> str:
        return " | ".join(pad(c, widths[i], aligns[i]) for i, c in enumerate(cells)).rstrip()

    sep = "-+-".join("-" * w for w in widths)
    return "\n".join([line(headers), sep, *(line(r) for r in rows)])


def tx_row(tx: Transaction) -> list[str]:
    return [
        tx.id,
        tx.date,
        tx.type,
        tx.category,
        f"{tx.amount:,}",
        truncate(tx.memo, 24),
        ",".join(tx.tags),
    ]


def transactions_table(txs: Sequence[Transaction]) -> str:
    return table(TX_HEADERS, [tx_row(t) for t in txs], align=TX_ALIGN)


def transaction_detail(tx: Transaction) -> str:
    lines = [
        f"  id       : {tx.id}",
        f"  날짜     : {tx.date}",
        f"  타입     : {tx.type}",
        f"  카테고리 : {tx.category}",
        f"  금액     : {money(tx.amount)}",
        f"  메모     : {tx.memo or '-'}",
        f"  태그     : {', '.join(tx.tags) or '-'}",
    ]
    return "\n".join(lines)


def summary_text(s: MonthlySummary, top: int) -> str:
    lines = [f"[{s.month} 월별 요약]"]
    if s.count == 0:
        lines.append("데이터 없음: 이 달에 기록된 거래가 없습니다.")
        if s.budget:
            lines.append(f"예산: {money(s.budget)} (사용률 0.0%)")
        return "\n".join(lines)

    label_w = 8
    lines += [
        f"{pad('총 수입', label_w)}: {money(s.income):>16}",
        f"{pad('총 지출', label_w)}: {money(s.expense):>16}",
        f"{pad('잔액', label_w)}: {money(s.balance):>16}",
    ]
    if s.budget is not None and s.usage_rate is not None:
        lines.append(f"{pad('예산', label_w)}: {money(s.budget):>16} (사용률 {s.usage_rate:.1f}%)")
        if s.over_budget:
            lines.append(f"[경고] 예산을 {money(s.over_budget)} 초과했습니다!")
        elif s.usage_rate >= 80:
            lines.append(f"[주의] 예산의 {s.usage_rate:.1f}%를 사용했습니다. 남은 예산 {money(s.budget - s.expense)}")
    else:
        lines.append(f"{pad('예산', label_w)}: 미설정 (budget set -month {s.month} -amount 금액)")

    lines.append("")
    lines.append(f"지출 TOP {top}")
    if not s.top_categories:
        lines.append("  (지출 없음)")
    for rank, (cat, amount) in enumerate(s.top_categories, start=1):
        share = amount / s.expense * 100 if s.expense else 0
        lines.append(f"{rank}) {pad(cat, 12)} {money(amount):>14} ({share:.1f}%)")
    return "\n".join(lines)


def rules_table(rules: Sequence[RecurringRule]) -> str:
    rows = [[r.id, f"매월 {r.day}일", r.type, r.category, f"{r.amount:,}", r.memo, ",".join(r.tags)] for r in rules]
    return table(("ID", "주기", "타입", "카테고리", "금액", "메모", "태그"), rows, align="llllrll")
