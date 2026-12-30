"""공통 관심사 데코레이터.

명령 함수(cmd_*)에는 '무엇을 할지'만 쓰고, 모든 명령에 똑같이 필요한
예외 처리 / 실행 로그 / 실행 시간 측정은 데코레이터로 감싼다.

    @log_execution     ← 3) 명령 이름, 종료 코드, 소요 시간을 app.log 에 기록
    @measure_time      ← 2) 실행 시간 측정 (-timing 옵션이면 화면에도 출력)
    @handle_errors     ← 1) 예외 → '[오류] 원인 / [힌트] 해결 방법' + 종료 코드
    def cmd_add(args) -> int: ...
"""

from __future__ import annotations

import argparse
import functools
import logging
import sys
import time
from typing import Callable

from budget_app.errors import AppError

logger = logging.getLogger("budget_app")

Command = Callable[[argparse.Namespace], int]

EXIT_OK = 0
EXIT_USER_ERROR = 1
EXIT_USAGE = 2
EXIT_FILE_ERROR = 3
EXIT_UNEXPECTED = 4
EXIT_INTERRUPTED = 130


def print_error(message: str, hint: str | None = None) -> None:
    print(f"[오류] {message}", file=sys.stderr)
    if hint:
        print(f"[힌트] {hint}", file=sys.stderr)


def handle_errors(func: Command) -> Command:
    """예외를 사용자용 메시지로 바꾸고 0이 아닌 종료 코드를 돌려준다. 스택트레이스는 화면에 출력하지 않는다."""

    @functools.wraps(func)
    def wrapper(args: argparse.Namespace) -> int:
        try:
            return func(args)
        except AppError as e:
            print_error(e.message, e.hint)
            return e.exit_code
        except (KeyboardInterrupt, EOFError):
            print("\n[중단] 입력이 중단되어 아무것도 저장하지 않았습니다.", file=sys.stderr)
            return EXIT_INTERRUPTED
        except PermissionError as e:
            print_error(f"파일 접근 권한이 없습니다: {e.filename}", "파일이 다른 프로그램(엑셀 등)에서 열려 있는지, 쓰기 권한이 있는지 확인하세요.")
            return EXIT_FILE_ERROR
        except OSError as e:
            print_error(f"파일을 읽거나 쓰지 못했습니다: {e.strerror} ({e.filename})", "경로와 디스크 공간을 확인하세요.")
            return EXIT_FILE_ERROR
        except Exception as e:  # 예상하지 못한 버그: 화면엔 요약만, 상세는 로그에
            logger.exception("unexpected error in %s", func.__name__)
            print_error(f"예상하지 못한 오류가 발생했습니다 ({type(e).__name__}: {e})", "data/app.log 의 기록을 확인하세요.")
            return EXIT_UNEXPECTED

    return wrapper


def measure_time(func: Command) -> Command:
    """명령 실행 시간을 재서 args._elapsed_ms 에 남기고, -timing 이면 화면에 출력한다."""

    @functools.wraps(func)
    def wrapper(args: argparse.Namespace) -> int:
        start = time.perf_counter()
        try:
            return func(args)
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000
            args._elapsed_ms = elapsed_ms
            if getattr(args, "timing", False):
                print(f"[시간] {elapsed_ms:.1f} ms", file=sys.stderr)

    return wrapper


def log_execution(func: Command) -> Command:
    """명령 시작/종료를 실행 로그(data/app.log)에 남긴다."""

    @functools.wraps(func)
    def wrapper(args: argparse.Namespace) -> int:
        name = getattr(args, "command_name", func.__name__)
        logger.info("start command=%s", name)
        code = func(args)
        elapsed = getattr(args, "_elapsed_ms", 0.0)
        level = logging.INFO if code == EXIT_OK else logging.WARNING
        logger.log(level, "end command=%s exit=%d elapsed_ms=%.1f", name, code, elapsed)
        return code

    return wrapper


def command(func: Command) -> Command:
    """세 데코레이터를 정해진 순서로 한 번에 적용하는 편의 데코레이터."""
    return log_execution(measure_time(handle_errors(func)))
