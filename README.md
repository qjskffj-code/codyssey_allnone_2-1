# 💰 나만의 용돈 기입장 (budget_app)

> **Codyssey 2-1 · 파일 기반 콘솔 가계부**
> 수입과 지출을 터미널 명령어로 기록하고, 검색·월별 요약·예산 경고·CSV 가져오기/내보내기까지 하는 Python 콘솔 프로그램입니다. 데이터는 JSONL 파일 4개에 영구 저장되며, 파일은 **제너레이터로 한 줄씩 스트리밍**해 읽고, 수정·삭제는 **임시 파일 + 원자적 교체**로 안전하게 저장합니다.

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="Standard Library" src="https://img.shields.io/badge/Dependencies-Standard%20Library%20Only-2E7D32?style=flat-square">
  <img alt="Storage" src="https://img.shields.io/badge/Storage-JSONL-000000?style=flat-square">
  <img alt="Tests" src="https://img.shields.io/badge/Tests-26%20passed-4EAA25?style=flat-square">
  <img alt="CLI" src="https://img.shields.io/badge/Interface-CLI-4EAA25?style=flat-square&logo=gnubash&logoColor=white">
</p>

---

## Summary

| 구분 | 내용 |
|---|---|
| 해결한 문제 | 용돈·지출을 기록하고, 이번 달에 얼마 썼는지와 예산 초과 여부를 바로 확인하기 |
| 실행 방식 | `python -m budget_app <command> [options]` |
| 기능 | add, list, search, summary, budget, category, update, delete, import, export (+ 보너스 backup, recurring) |
| 저장 | JSONL 파일 4개 (`transactions` / `categories` / `budgets` / `recurring`) + id 번호용 `meta.json` |
| 구조 | 모델 / 저장소 / 서비스 / CLI 계층으로 모듈 분리 (8개 모듈) |
| 스트리밍 | 모든 읽기는 `yield` 제너레이터, 목록은 `heapq.nlargest` 로 상위 N건만 메모리에 유지 |
| 안전성 | 임시 파일에 쓰고 `os.replace` 로 교체, 손상된 줄은 줄 번호와 함께 오류, 깨진 CSV 가져오기는 전체 롤백 |
| 공통 기능 분리 | 데코레이터 3개: 예외 처리 / 실행 시간 측정 / 실행 로그 |
| 오류 출력 | 스택트레이스 대신 `[오류] 원인` + `[힌트] 해결 방법`, 종료 코드 0이 아닌 값 |
| 보너스 | 백업, 반복 내역, 테이블 정렬(한글 폭 계산), 저장 원자성 강화 (4개 모두) |
| 외부 의존성 | 없음 (표준 라이브러리만 사용) |

### 바로가기

- [실행 방법](#실행-방법)
- [명령어 요약](#명령어-요약)
- [주요 명령 예시](#주요-명령-예시)
- [저장 파일 위치와 형식](#저장-파일-위치와-형식)
- [CSV 가져오기/내보내기 스키마](#csv-가져오기내보내기-스키마)
- [동작 정책 (고정한 규칙)](#동작-정책-고정한-규칙)
- [설계: 계층과 모듈](#설계-계층과-모듈)
- [핵심 개념: 제너레이터 · 데코레이터 · 타입 힌트](#핵심-개념)
- [예외 처리와 종료 코드](#예외-처리와-종료-코드)
- [보너스 과제](#보너스-과제)
- [테스트](#테스트)
- [공식 미션 요구사항 체크리스트](#공식-미션-요구사항-체크리스트)
- [오류 해결 기록](#troubleshooting)

---

## 실행 방법

**환경:** Python 3.10 이상. 설치할 패키지는 없습니다.

```bash
# 1) 프로젝트 폴더로 이동 (budget_app 폴더가 보이는 위치)
cd budget-ledger

# 2) 도움말 보기
python -m budget_app -help
python -m budget_app add -help        # 명령별 도움말

# 3) 첫 거래 추가 (data 폴더와 저장 파일이 자동 생성됨)
python -m budget_app add
```

- Windows에서 `python` 이 안 되면 `py -m budget_app ...` 으로 실행하세요.
- 옵션은 미션 규칙에 따라 **하이픈 1개(`-limit`)** 로 표기합니다. 습관적으로 `--limit` 처럼 2개를 써도 똑같이 동작합니다.
- 모든 명령에서 `-data-dir 폴더` 로 저장 폴더를 바꿀 수 있습니다. (기본 `./data`, 환경 변수 `BUDGET_APP_DATA_DIR` 로도 지정 가능)
- 모든 명령에서 `-timing` 을 붙이면 실행 시간(ms)도 출력합니다.

---

## 명령어 요약

| 명령 | 입력 방식 | 설명 |
|---|---|---|
| `add` | 대화형 | 날짜 → 타입 → 카테고리 → 금액 → 메모 → 태그 순서로 입력, 저장 후 id 출력 |
| `list [-limit N]` | 옵션 | 최신순 목록 (기본 10건) |
| `search [-from] [-to] [-category] [-type] [-q] [-tag] [-limit]` | 옵션 | 조건 검색, 최신순 |
| `summary [-month YYYY-MM] [-top N]` | 옵션 | 총수입/총지출/잔액, 예산 사용률·초과 경고, 지출 TOP N (기본 이번 달, TOP 3) |
| `budget set -month YYYY-MM -amount 금액` | 옵션 | 월 예산 저장 (이미 있으면 덮어쓰기) |
| `budget show [-month YYYY-MM]` | 옵션 | 예산 조회 (월 생략 시 전체) |
| `category add [-name 이름]` | 대화형/옵션 | 카테고리 추가 (`-name` 생략 시 입력받음) |
| `category list` | - | 카테고리 목록 + 사용 중인 거래 수 |
| `category remove -name 이름 [-replace 대체]` | 옵션 | 카테고리 삭제 (사용 중이면 `-replace` 필요) |
| `update -id ID [-date] [-type] [-category] [-amount] [-memo] [-tags]` | **옵션 방식 (고정)** | 지정한 항목만 수정 |
| `delete -id ID` | 옵션 | 거래 삭제 |
| `export -out 파일.csv (-month YYYY-MM \| -from -to) [-force]` | 옵션 | 조건에 맞는 거래를 CSV로 저장 (기간 필수) |
| `import -from 파일.csv [-strict]` | 옵션 | CSV 거래 일괄 등록. 깨진 CSV는 전체 취소, 줄 오류는 건너뛰고 보고 (`-strict` 면 줄 오류 1건에도 전체 취소) |
| `backup` | - | (보너스) 타임스탬프 폴더로 전체 백업 |
| `recurring add / list / remove -id / apply -month` | 대화형/옵션 | (보너스) 반복 내역 등록·생성 |

---

## 주요 명령 예시

아래 출력은 실제 실행 결과입니다.

### 거래 추가 (대화형, 잘못 입력하면 다시 묻기)

```text
$ python -m budget_app add
거래를 추가합니다. (Ctrl+C: 취소)
날짜(YYYY-MM-DD, 엔터=2026-12-24): 2024-13-40
[오류] 존재하지 않는 날짜입니다: 2024-13-40
[힌트] 월은 01~12, 일은 그 달의 마지막 날까지 입력하세요. 예: 2024-02-29
다시 입력하세요. (1/5)
날짜(YYYY-MM-DD, 엔터=2026-12-24): 2024-01-15
타입(income/expense): expense
  등록된 카테고리: food, transport, rent, shopping, culture, allowance, salary, etc
카테고리: food
금액(양수): 15000
메모(선택): 점심
태그(쉼표로 구분, 없으면 엔터): meal
[저장 완료] id=TX-000001
```

- 날짜는 엔터만 누르면 오늘 날짜가 들어갑니다.
- 금액은 `15,000` 이나 `15000원` 으로 써도 됩니다. 타입은 `수입`/`지출` 도 받습니다.
- 같은 항목을 5번 잘못 입력하면 아무것도 저장하지 않고 종료합니다(종료 코드 1).

### 목록 / 검색

```text
$ python -m budget_app list -limit 3
ID        | 날짜       | 타입    | 카테고리  |    금액 | 메모     | 태그
----------+------------+---------+-----------+---------+----------+---------------
TX-000005 | 2024-02-02 | expense | transport |   1,250 | 버스     | commute
TX-000004 | 2024-01-20 | expense | rent      | 150,000 | 월세     |
TX-000003 | 2024-01-09 | expense | culture   |  14,000 | 영화     | movie,friend
(3건)

$ python -m budget_app search -from 2024-01-01 -to 2024-01-31 -type expense -q 영화
$ python -m budget_app search -tag movie
$ python -m budget_app search -category food -limit 5
```

### 예산 + 월별 요약

```text
$ python -m budget_app budget set -month 2024-01 -amount 150000
[저장 완료] 2024-01 예산 150,000원

$ python -m budget_app summary -month 2024-01 -top 3
[2024-01 월별 요약]
총 수입 :         300,000원
총 지출 :         172,500원
잔액    :         127,500원
예산    :         150,000원 (사용률 115.0%)
[경고] 예산을 22,500원 초과했습니다!

지출 TOP 3
1) rent               150,000원 (87.0%)
2) culture             14,000원 (8.1%)
3) food                 8,500원 (4.9%)

$ python -m budget_app summary -month 2024-03
[2024-03 월별 요약]
데이터 없음: 이 달에 기록된 거래가 없습니다.
```

사용률이 80% 이상이면 `[주의]`, 100%를 넘으면 `[경고]` 문구가 나옵니다.

### 카테고리

```text
$ python -m budget_app category add
카테고리명: 식비
[저장 완료] category=식비

$ python -m budget_app category list
- food  (거래 1건)
- transport  (거래 1건)
- rent
...

$ python -m budget_app category remove -name food
[오류] 'food' 카테고리를 쓰는 거래 1건, 반복 내역 0건이 있어 삭제할 수 없습니다.
[힌트] 대체 카테고리를 지정하세요. 예: category remove -name food -replace etc

$ python -m budget_app category remove -name food -replace 식비
[이동 완료] 1건의 거래를 '식비' 카테고리로 옮겼습니다.
[삭제 완료] category=food
```

### 수정 / 삭제

```text
$ python -m budget_app update -id TX-000003 -amount 18000 -memo "버스" -tags "commute"
[수정 완료] id=TX-000003
수정 전:
  ...
  금액     : 20,000원
  메모     : -
수정 후:
  ...
  금액     : 18,000원
  메모     : 버스

$ python -m budget_app delete -id TX-000002
[삭제 완료] id=TX-000002 (2024-01-14 income salary 3,000,000원)

$ python -m budget_app delete -id TX-000002
[오류] 없는 거래 id입니다: TX-000002
[힌트] python -m budget_app list 또는 search 로 id를 확인하세요. 예: TX-000012
```

메모나 태그를 지우려면 빈 값을 주면 됩니다: `update -id TX-000003 -memo "" -tags ""`

### 내보내기 / 가져오기

```text
$ python -m budget_app export -out export.csv -month 2024-01
[완료] export.csv (4 records)

$ python -m budget_app export -out export.csv -from 2024-01-01 -to 2024-02-28 -force
[완료] export.csv (5 records)

$ python -m budget_app import -from samples/import_with_errors.csv
  [줄 오류] 6번째 줄: 금액은 0보다 큰 양수여야 합니다.
  [줄 오류] 7번째 줄: 존재하지 않는 날짜입니다: 2024-02-30
  [줄 오류] 8번째 줄: 등록되지 않은 카테고리입니다: unknown
  [줄 오류] 9번째 줄: 허용되지 않은 타입입니다: 'spend'
[완료] imported=5, skipped=4

$ python -m budget_app import -from samples/import_with_errors.csv -strict
  [줄 오류] 6번째 줄: 금액은 0보다 큰 양수여야 합니다.
  ...
[오류] -strict 모드에서 줄 오류 4건이 발견되어 가져오기를 전체 취소했습니다. 저장된 거래는 없습니다.
[힌트] 위 줄들을 고친 뒤 다시 실행하거나, 오류 줄만 건너뛰려면 -strict 없이 실행하세요.

$ python -m budget_app import -from broken.csv        # 2번째 줄의 따옴표가 닫히지 않은 파일
[오류] CSV 구조가 깨져 있습니다 (2번째 줄 근처: unexpected end of data). 가져오기를 전체 취소했습니다(저장된 거래 없음).
[힌트] 따옴표(")가 짝이 맞는지, 메모에 쉼표가 있으면 따옴표로 감쌌는지 확인하세요.
```

`samples/` 폴더에 바로 써 볼 수 있는 CSV 2개가 있습니다. (`import_sample.csv`: 정상 5건, `import_with_errors.csv`: 정상 5건 + 오류 4건)

---

## 저장 파일 위치와 형식

기본 위치는 실행한 폴더 기준 `./data/` 이고, `-data-dir` 옵션으로 바꿀 수 있습니다. 첫 실행 때 파일이 없으면 자동으로 만들고 `[안내]` 메시지를 출력합니다.

```text
data/
├── transactions.jsonl   # 거래 내역 (1줄 = 거래 1건)
├── categories.jsonl     # 카테고리 목록
├── budgets.jsonl        # 월별 예산
├── recurring.jsonl      # (보너스) 반복 내역 규칙
├── meta.json            # 마지막으로 발급한 id 번호 (삭제된 id 재사용 방지)
├── app.log              # 실행 로그 (명령, 종료 코드, 소요 시간)
└── backups/             # (보너스) backup 명령 결과
```

**형식: JSONL (JSON Lines)**, UTF-8. 한 줄에 JSON 객체 하나씩 저장합니다.

```jsonl
{"id": "TX-000001", "type": "expense", "date": "2024-01-15", "amount": 15000, "category": "food", "memo": "점심", "tags": ["meal"]}
{"id": "TX-000002", "type": "income", "date": "2024-01-14", "amount": 3000000, "category": "salary", "memo": "월급", "tags": []}
```

| 파일 | 필드 |
|---|---|
| transactions.jsonl | `id`(TX-000001 형식, 유일), `type`(income/expense), `date`(YYYY-MM-DD), `amount`(양의 정수), `category`, `memo`, `tags`(문자열 배열), `recurring_id`(반복 내역으로 생성된 경우만) |
| categories.jsonl | `name` |
| budgets.jsonl | `month`(YYYY-MM), `amount` |
| recurring.jsonl | `id`(RC-001), `day`(1~31), `type`, `category`, `amount`, `memo`, `tags` |

**JSONL을 고른 이유**
- 한 줄이 한 건이라 파일을 **한 줄씩 읽는 스트리밍**과 잘 맞습니다. (JSON 배열 하나로 저장하면 전체를 읽어야 파싱할 수 있음)
- 추가(add)는 파일 끝에 한 줄만 붙이면 됩니다.
- 태그처럼 목록인 값을 CSV보다 자연스럽게 저장할 수 있고, 손상되어도 **몇 번째 줄**이 문제인지 바로 알 수 있습니다.

---

## CSV 가져오기/내보내기 스키마

공통: **UTF-8, 첫 줄 헤더 포함**. 컬럼 순서는 아래와 같이 고정합니다.

| column | required | 설명 |
|---|---|---|
| date | Y | YYYY-MM-DD |
| type | Y | income / expense |
| category | Y | 등록된 카테고리 |
| amount | Y | 양수 정수 |
| memo | N | 문자열 |
| tags | N | 쉼표(,) 구분 문자열 (쉼표가 있으면 `"a,b"` 처럼 따옴표로 감쌈) |

```csv
date,type,category,amount,memo,tags
2024-01-03,income,allowance,300000,1월 용돈,"monthly,family"
2024-01-05,expense,food,8500,편의점,
```

- **import**: id는 프로그램이 새로 발급하므로 CSV에 넣지 않습니다. 엑셀에서 저장한 BOM 있는 UTF-8도 읽습니다. 오류 처리 기준은 아래 [가져오기 오류 처리와 롤백 정책](#가져오기-오류-처리와-롤백-정책)에 고정해 두었습니다.
- **export**: `-month` 또는 `-from`/`-to` 중 하나는 반드시 필요합니다(`-month` 와 `-from/-to` 동시 사용은 오류). `-category`, `-type`, `-q`, `-tag` 조건을 함께 쓸 수 있습니다. 같은 이름의 파일이 있으면 덮어쓰지 않고 오류를 내며, `-force` 를 붙여야 덮어씁니다. 저장 순서는 입력된 순서입니다(스트리밍으로 한 건씩 바로 씀).

### 가져오기 오류 처리와 롤백 정책

가져오기는 **"전부 반영" 아니면 "하나도 반영 안 함"** 둘 중 하나만 일어나도록 만들었습니다. 일부만 들어간 채 멈추는 경우가 없습니다.

| 구분 | 해당하는 경우 | 처리 | 종료 코드 |
|---|---|---|---|
| **치명적 오류** | 파일 없음, UTF-8이 아님, 필수 헤더(date/type/category/amount) 없음, **따옴표가 닫히지 않는 등 CSV 구조가 깨짐**, 저장 중 디스크 오류 | 가져오기 **전체 취소(롤백)**. 앞쪽 줄이 정상이었어도 하나도 저장하지 않음 | 1 (저장 오류는 3) |
| **줄 오류** | 날짜·금액·타입 형식 오류, 미등록 카테고리, 필수 값이 빈 칸, 값 개수가 헤더와 다름 | 기본: 그 줄만 건너뛰고 줄 번호·사유를 보고한 뒤 나머지 반영 | 0 |
| **줄 오류 + `-strict`** | 위 줄 오류가 1건이라도 있음 | 줄 오류 목록을 보여 주고 **전체 취소** | 1 |

**구분한 기준:** 줄 오류는 "그 줄의 값이 틀린 것"이라 다른 줄은 믿을 수 있습니다. 반면 따옴표가 깨지면 그 뒤 줄들의 칸 나누기가 전부 어긋날 수 있어, 어디까지가 정상인지 프로그램이 판단할 수 없습니다. 그래서 구조 오류는 파일 전체를 신뢰하지 않고 취소합니다. 은행 이체 파일처럼 한 건도 틀리면 안 되는 데이터는 `-strict` 로 가져오면 됩니다.

**롤백을 보장하는 방법 (2단계 처리)**

```mermaid
flowchart LR
    A[CSV 파일] --> B["1단계 검증<br/>끝까지 읽으며 통과한 줄만<br/>임시 파일에 모음"]
    B -- 치명적 오류 --> X["전체 취소<br/>거래 파일 그대로"]
    B -- "-strict 이고 줄 오류 있음" --> X
    B -- 통과 --> C["2단계 반영<br/>기존 거래 + 새 거래를<br/>임시 파일에 씀"]
    C -- os.replace --> D[transactions.jsonl 교체]
    C -- 쓰기 실패 --> X
```

1. **1단계(검증):** CSV를 끝까지 읽는 동안 `transactions.jsonl` 은 건드리지 않습니다. 통과한 줄은 메모리 대신 임시 파일에 모아서, 큰 CSV도 스트리밍으로 처리합니다.
2. **2단계(반영):** 1단계가 끝까지 성공했을 때만 "기존 거래 + 새 거래"를 임시 파일에 쓰고 `os.replace` 로 한 번에 교체합니다. 이 단계에서 디스크 오류가 나도 원본은 그대로입니다.
3. id는 2단계에 들어갈 때 발급합니다. 반영 직전에 실패하면 그 번호는 비어 있게 되지만(예: TX-000006 다음이 TX-000009), id가 겹치는 일은 없습니다.

---

## 동작 정책 (고정한 규칙)

미션에서 "하나를 골라 문서에 고정하라"고 한 항목들입니다.

| 항목 | 선택 | 내용 |
|---|---|---|
| 저장 포맷 | **JSONL** | 위 [저장 파일](#저장-파일-위치와-형식) 참고 |
| 빈 카테고리 파일 | **안 A: 기본 카테고리 자동 생성** | `food, transport, rent, shopping, culture, allowance, salary, etc` 8개 생성. 마지막 1개 카테고리는 삭제할 수 없게 막아, 사용 중에 카테고리가 0개가 되는 일은 없습니다. |
| update 방식 | **안 A: 옵션 기반** | `update -id <id> [-date] [-type] [-category] [-amount] [-memo] [-tags]`. 지정한 항목만 바뀌고, 바꿀 항목이 하나도 없으면 오류. |
| CSV 가져오기 오류 | **치명적 오류는 전체 롤백, 줄 오류는 건너뛰기(`-strict` 면 전체 취소)** | [가져오기 오류 처리와 롤백 정책](#가져오기-오류-처리와-롤백-정책) 참고 |
| 사용 중 카테고리 삭제 | **기본은 막음 + 대체 카테고리 지정 시 이동 후 삭제** | `-replace` 없이 삭제하면 사용 건수를 알려 주고 거부. `-replace etc` 를 주면 거래·반복 내역을 `etc` 로 옮긴 다음 삭제. |
| 카테고리 이름 | 앞뒤 공백 제거, 영문은 소문자로 통일 | `Food` 와 `food` 는 같은 카테고리. 쉼표와 `|` 는 사용 불가. |
| id 발급 | `TX-000001` 부터 1씩 증가 | `meta.json` 에 마지막 번호를 저장해서, 삭제된 id가 다시 쓰이지 않습니다. |
| 최신순 | 날짜 내림차순, 같은 날짜면 나중에 등록한 거래가 먼저 | |
| 검색 | 기간은 시작일·종료일 포함, `-q` 는 메모에서 대소문자 무시 부분 일치, `-tag` 는 태그 정확히 일치(대소문자 무시) | |

---

## 설계: 계층과 모듈

```mermaid
flowchart TD
    U[사용자 터미널] --> CLI["cli.py<br/>명령어 해석 · 대화형 입력 · 출력"]
    CLI -. 감싸기 .-> DEC["decorators.py<br/>예외 처리 · 시간 측정 · 로그"]
    CLI --> FMT["formatting.py<br/>테이블 정렬 · 금액 표기"]
    CLI --> SVC["services.py<br/>LedgerService: 업무 규칙"]
    SVC --> VAL["validators.py<br/>입력 검증 규칙"]
    SVC --> REPO["storage.py<br/>JsonlFile · Repository/Store"]
    REPO --> FILES[("data/*.jsonl")]
    SVC --> MOD["models.py<br/>dataclass 모델"]
    REPO --> MOD
```

| 계층 | 모듈 | 책임 | 하지 않는 일 |
|---|---|---|---|
| CLI | `cli.py` | argparse 옵션 정의, `input()` 으로 묻기, 결과 출력 | 파일을 직접 열지 않음, 업무 규칙 판단 안 함 |
| 공통 관심사 | `decorators.py` | 예외 → 사용자 메시지·종료 코드, 실행 시간, 실행 로그 | 명령의 내용은 모름 |
| 출력 포맷 | `formatting.py` | 한글 폭을 고려한 테이블, 요약 화면 문구 | 계산 안 함 |
| 서비스 | `services.py` | 카테고리 존재 확인, id 발급, 집계, 예산 사용률, 삭제 정책, CSV 처리 | `print`/`input` 안 함 → 화면 없이 테스트 가능 |
| 검증 | `validators.py` | 날짜·월·금액·타입·태그·카테고리 이름 규칙 (대화형/옵션/CSV/파일 읽기 공통) | |
| 저장소 | `storage.py` | JSONL 스트리밍 읽기, 추가, 원자적 재작성, 손상 감지 | 업무 규칙 모름 |
| 모델 | `models.py` | `Transaction`, `Category`, `Budget`, `RecurringRule`, `SearchFilter`, `MonthlySummary`, `ImportResult` (dataclass) | |
| 예외 | `errors.py` | `AppError`(원인+힌트) 와 하위 예외 | |

**이렇게 나눈 이유:** 저장 형식을 CSV로 바꾸고 싶으면 `storage.py` 만, 화면 문구를 바꾸고 싶으면 `formatting.py`/`cli.py` 만 고치면 됩니다. 서비스가 화면을 모르기 때문에 자동 테스트에서 `LedgerService` 를 바로 호출해 검증할 수 있었습니다.

```text
budget-ledger/
├── budget_app/
│   ├── __init__.py
│   ├── __main__.py      # python -m budget_app 진입점
│   ├── cli.py
│   ├── decorators.py
│   ├── errors.py
│   ├── formatting.py
│   ├── models.py
│   ├── services.py
│   ├── storage.py
│   └── validators.py
├── samples/             # 가져오기 연습용 CSV
├── tests/               # unittest 자동 테스트 26개
├── .gitignore           # data/, 로그, 캐시 제외
└── README.md
```

---

## 핵심 개념

### 1. 제너레이터로 스트리밍 처리 (`yield`)

```python
# storage.py
def iter_records(self) -> Iterator[tuple[int, dict[str, Any]]]:
    with self.path.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):   # 파일을 한 줄씩 읽음
            ...
            yield lineno, json.loads(line)            # 한 건 넘기고 여기서 멈춤
```

- `yield` 가 있는 함수는 호출해도 바로 실행되지 않고 **"다음 값 주세요"(next) 할 때마다 한 줄씩** 실행됩니다. 그래서 메모리에는 항상 거래 한 건만 있습니다.
- `list` 명령은 `heapq.nlargest(limit, 제너레이터, key=...)` 를 씁니다. 거래가 100만 건이어도 "지금까지 가장 최신인 N건"만 기억하며 끝까지 훑기 때문에 메모리 사용량이 N건 수준입니다.
- `summary` 는 거래를 쌓아 두지 않고 합계 변수만 갱신합니다. `export` 는 한 건 읽을 때마다 바로 CSV에 씁니다.
- `search` 는 조건에 **맞는 거래만** 정렬을 위해 모읍니다(`-limit N` 을 주면 N건만 유지).

### 2. 데코레이터로 공통 기능 분리

모든 명령에 똑같이 필요한 일(예외 처리, 시간 측정, 로그)을 명령 함수마다 복사하지 않고, 함수를 감싸는 데코레이터로 한 번만 작성했습니다.

```python
# decorators.py
def handle_errors(func: Command) -> Command:
    @functools.wraps(func)
    def wrapper(args: argparse.Namespace) -> int:
        try:
            return func(args)
        except AppError as e:
            print_error(e.message, e.hint)   # [오류] 원인 / [힌트] 해결 방법
            return e.exit_code               # 0이 아닌 종료 코드
        ...
    return wrapper

def command(func):   # 세 데코레이터를 정해진 순서로 적용
    return log_execution(measure_time(handle_errors(func)))

# cli.py
@command
def cmd_delete(args: argparse.Namespace) -> int:
    svc = open_service(args)
    tx = svc.delete_transaction(args.id)     # 없는 id면 NotFoundError를 던지기만 함
    print(f"[삭제 완료] id={tx.id} ...")
    return EXIT_OK
```

| 데코레이터 | 하는 일 |
|---|---|
| `handle_errors` | 예외를 `[오류]`/`[힌트]` 로 바꾸고 종료 코드 반환. 예상 못 한 버그는 화면에 요약만, 상세 내용은 `app.log` 에 기록 |
| `measure_time` | `time.perf_counter()` 로 실행 시간 측정, `-timing` 옵션이면 화면 출력 |
| `log_execution` | `data/app.log` 에 `start command=list` / `end command=list exit=0 elapsed_ms=1.1` 기록 |

명령 함수 안에는 `try/except` 가 하나도 없고 "무엇을 할지"만 남습니다.

### 3. 타입 힌트로 입출력 계약 명확히 하기

```python
def list_recent(self, limit: int) -> list[Transaction]: ...
def get_budget(self, month: str) -> Optional[Budget]: ...          # 없을 수 있음을 명시
def delete(self, tx_id: str) -> Optional[Transaction]: ...         # 없으면 None
def update_transaction(self, tx_id: str, changes: dict[str, Any]) -> tuple[Transaction, Transaction]: ...
TxType = Literal["income", "expense"]                               # 허용 값 2개로 제한
```

- `Optional[Budget]` 을 보면 호출하는 쪽에서 "예산이 없을 때"를 처리해야 한다는 걸 함수 본문을 안 읽어도 알 수 있습니다. 실제로 `summary` 는 `budget.amount if budget else None` 으로 처리합니다.
- `update_transaction` 이 `(수정 전, 수정 후)` 튜플을 돌려준다는 걸 타입이 알려 주므로 CLI는 두 값을 그대로 화면에 비교 출력합니다.
- `Command = Callable[[argparse.Namespace], int]` 로 "명령 함수는 종료 코드(int)를 돌려준다"는 약속을 정했고, 데코레이터도 이 약속을 기준으로 작성했습니다.

---

## 예외 처리와 종료 코드

| 종료 코드 | 의미 | 예 |
|---|---|---|
| 0 | 정상 종료 | |
| 1 | 입력/규칙 오류 | 날짜 형식 오류, 음수 금액, 없는 id, 미등록 카테고리, 사용 중 카테고리 삭제 |
| 2 | 명령어 사용법 오류 | 없는 옵션, 필수 옵션 누락, `-limit abc` |
| 3 | 저장 파일 오류 | JSONL 줄 손상, 저장 폴더 경로가 파일, 권한 없음 |
| 4 | 예상하지 못한 오류 | 버그 (상세는 `app.log`) |
| 130 | 사용자가 Ctrl+C로 중단 | 아무것도 저장하지 않음 |

```text
$ python -m budget_app list -limit 0
[오류] 명령어 사용법이 올바르지 않습니다: argument -limit/--limit: 1 이상의 정수여야 합니다: 0
[힌트] python -m budget_app list -help 로 사용법을 확인하세요.

$ python -m budget_app list        # transactions.jsonl 8번째 줄을 일부러 망가뜨린 뒤
[오류] 저장 파일이 손상되었습니다: data/transactions.jsonl 8번째 줄 (JSON 형식이 아닙니다)
[힌트] 해당 줄을 직접 고치거나 지우세요. backups 폴더의 백업 파일로 되돌릴 수도 있습니다.
```

**손상된 줄을 건너뛰지 않는 이유:** 건너뛴 상태로 update/delete가 파일을 다시 쓰면 그 줄이 영원히 사라집니다. 데이터를 지키기 위해 멈추고 위치를 알려 주는 쪽을 택했습니다.

---

## 보너스 과제

| 보너스 | 구현 | 사용법 |
|---|---|---|
| 1. 백업 | `data/backups/backup_20261224_071443/` 처럼 타임스탬프 폴더에 저장 파일 전체 복사 | `python -m budget_app backup` |
| 2. 반복 내역 | 매월 N일 규칙 등록 → 원하는 달에 거래로 생성. 이미 생성한 달은 건너뛰어 두 번 실행해도 중복 없음. 31일 규칙은 2월에 말일(29일)로 생성 | `recurring add` → `recurring apply -month 2024-02` |
| 3. 테이블 정렬 | `unicodedata.east_asian_width` 로 한글을 2칸으로 계산해 열 맞춤, 금액은 오른쪽 정렬 | `list`, `search` 등 |
| 4. 저장 원자성 | update/delete/카테고리 이동/예산 덮어쓰기/export 모두 임시 파일 → `fsync` → `os.replace` | 자동 |

```text
$ python -m budget_app recurring apply -month 2024-02
ID        | 날짜       | 타입    | 카테고리  |    금액 | 메모    | 태그
----------+------------+---------+-----------+---------+---------+------
TX-000006 | 2024-02-25 | income  | allowance | 300,000 | 월 용돈 |
TX-000007 | 2024-02-29 | expense | rent      | 150,000 | 월세    | fixed
[완료] created=2, skipped=0
```

**원자적 교체가 필요한 이유:** 파일을 직접 열어 덮어쓰다가 중간에 전원이 꺼지면 앞부분만 쓰인 파일이 남습니다. 같은 폴더에 임시 파일을 다 쓴 뒤 `os.replace` 로 이름을 바꾸면, 운영체제가 교체를 한 번에 처리하므로 "이전 파일" 또는 "새 파일" 둘 중 하나만 남습니다.

---

## 테스트

```bash
python -m unittest discover -s tests -v
```

표준 라이브러리 `unittest` 로 26개 테스트를 작성했고, Python 3.10과 3.13에서 모두 통과했습니다. 각 테스트는 임시 폴더를 저장 폴더로 써서 실제 `data/` 를 건드리지 않습니다.

| 분류 | 확인 내용 |
|---|---|
| 초기화 | 파일 3개 이상 생성, 기본 카테고리 생성 |
| add/list | 잘못된 입력 재입력, 최신순·limit, 삭제 후 id 재사용 안 함, `iter_all` 이 제너레이터인지 |
| search/summary | 기간·타입·키워드·태그 조건, 예산 사용률·초과 금액, 데이터 없는 달, 예산 덮어쓰기·영구 저장 |
| update/delete | 수정·없는 id, 삭제·없는 id, **교체 중 오류가 나도 원본 파일 유지** |
| category | 사용 중 삭제 차단 → `-replace` 로 이동 후 삭제, 중복 추가 |
| CSV | 기간 없는 export 거부, export → import 왕복(쉼표 든 메모·태그), 잘못된 줄 건너뛰기 |
| CSV 롤백 | 정상 줄 뒤에 따옴표가 깨진 CSV, UTF-8 아닌 파일, `-strict` 줄 오류, 반영 중 디스크 오류 → **거래 파일이 바이트 단위로 그대로인지** 확인, 값 개수 불일치는 줄 오류로 처리 |
| 견고성 | 손상된 줄 번호 보고·종료 코드 3·스택트레이스 없음, `-help` 종료 코드 0, 사용법 오류 2 |
| 보너스 | 반복 내역 중복 방지·말일 처리, 백업 파일 생성 |

---

## 공식 미션 요구사항 체크리스트

| 요구사항 | 상태 | 위치/방법 |
|---|---|---|
| `python -m budget_app <command>` 실행 | ✅ | `__main__.py` |
| 모든 명령 `-help` | ✅ | `-h`, `-help`, `--help` 모두 지원 |
| 옵션 표기 `-` 통일 | ✅ | `-limit`, `-from`, `-month` … (`--` 도 허용) |
| add 대화형 + id 출력 | ✅ | `cmd_add` |
| list 최신순, `-limit`, 스트리밍 | ✅ | `list_recent` + `heapq.nlargest` |
| search `-from/-to/-category/-type/-q/-tag`, 최신순, 스트리밍 | ✅ | `SearchFilter`, `iter_matching` |
| summary 총수입/총지출/잔액, TOP N, 데이터 없음 | ✅ | `summarize`, `summary_text` |
| budget set + summary 사용률·초과 경고 + 영구 저장 | ✅ | `budgets.jsonl` |
| category add/list/remove, 사용 중 처리 | ✅ | 삭제 차단 + `-replace` |
| update(옵션 방식 고정), 없는 id 처리 | ✅ | `cmd_update` |
| delete `-id`, 없는 id 처리 | ✅ | `cmd_delete` |
| import/export CSV, 처리 건수 출력, export 기간 필수 | ✅ | `import_csv`, `export_csv` (깨진 CSV 전체 롤백) |
| Transaction 필드(id/type/date/amount/category/memo/tags), dataclass | ✅ | `models.py` |
| 클래스 2개 이상 | ✅ | 모델 7개 + 저장소 6개 + 서비스 1개 |
| 입력 검증(날짜/금액/type/category) | ✅ | `validators.py` |
| 저장 파일 3개 이상, `./data` 기본, `-data-dir` 변경 | ✅ | 4개 JSONL + meta.json |
| 초기 실행 자동 생성/안내, 빈 카테고리 정책 | ✅ | 안 A |
| update/delete 안정성 | ✅ | 임시 파일 + `os.replace` |
| 데코레이터 1개 이상 실제 적용 | ✅ | 3개, 모든 명령에 적용 |
| 스택트레이스 금지, 원인+힌트, 종료 코드 | ✅ | `handle_errors`, 종료 코드 표 |
| 모듈 3개 이상 | ✅ | 8개 모듈 |
| 표준 라이브러리만 | ✅ | argparse, json, csv, heapq, dataclasses, logging 등 |
| README(실행 방법, 저장 위치/형식, 명령 예시, CSV 스키마) | ✅ | 이 문서 |
| 보너스 1~4 | ✅ | [보너스 과제](#보너스-과제) |

---

## Troubleshooting

| 상황 | 원인 | 해결 |
|---|---|---|
| 첫 실행인데 "저장 폴더를 만들었다"가 아니라 "없던 파일을 만들었다"고 나옴 | 실행 로그(`app.log`)를 준비하면서 `data` 폴더가 먼저 생겨, "폴더가 없으면 첫 실행"이라는 판단이 틀어짐 | 첫 실행 판단 기준을 "폴더 존재"가 아니라 "저장 파일이 하나도 없는가"로 변경 |
| 삭제한 거래의 id가 다음 추가 때 다시 나옴 | "가장 큰 id + 1"로 발급하면 마지막 거래를 지운 뒤 같은 번호가 재발급됨 | `meta.json` 에 마지막 발급 번호를 저장 |
| 요약 화면에서 `총 수입`과 `잔액`의 콜론 위치가 어긋남 | 한글은 터미널에서 2칸인데 `len()` 은 1로 셈 | `display_width()` 로 화면 폭을 계산해 맞춤 |
| `-amount -5` 가 옵션 이름으로 오해될까 걱정 | argparse는 음수처럼 생긴 옵션이 정의돼 있지 않으면 값으로 받음 | 값으로 들어온 뒤 검증 단계에서 "양수여야 합니다" 오류 출력 |
| (동료평가 #16) 깨진 CSV를 가져오면 앞쪽 정상 줄만 저장된 채 멈출 수 있었음 | 1,000건씩 바로 저장하면서 읽었고, 구조 오류가 나기 전까지 쌓인 줄을 먼저 저장해 버림. 치명적 오류와 줄 오류의 기준도 문서에 없었음 | 검증(1단계)과 반영(2단계)을 분리해 구조 오류면 전체 롤백, 오류 구분 표와 `-strict` 옵션 추가, 롤백 테스트 5개 추가 |
| 엑셀에서 저장한 CSV를 가져오면 첫 컬럼 이름이 깨짐 | 엑셀의 UTF-8 CSV는 맨 앞에 BOM 문자가 붙음 | `encoding="utf-8-sig"` 로 읽음 |

---

## 이 과제로 설명할 수 있어야 하는 것

1. **파일 기반 CRUD:** 추가는 파일 끝에 한 줄 append, 수정·삭제는 전체를 새로 쓰되 임시 파일 + 원자적 교체로 처리한다.
2. **계층 분리:** CLI는 묻고 보여 주기, 서비스는 규칙, 저장소는 파일, 모델은 데이터 모양. 한 계층을 바꿔도 다른 계층은 그대로다.
3. **제너레이터:** `yield` 는 값을 하나 넘기고 멈췄다가 다음 요청 때 이어서 실행되므로, 파일 크기와 상관없이 메모리에는 한 줄만 올라간다.
4. **데코레이터:** 함수를 받아 기능을 덧붙인 새 함수를 돌려주는 함수. 예외 처리·로그·시간 측정을 명령마다 반복하지 않고 한곳에서 관리한다.
5. **타입 힌트:** `Optional[Budget]` 처럼 "없을 수도 있음"을 함수 선언에서 드러내면, 호출하는 쪽이 그 경우를 빠뜨리지 않게 된다.
