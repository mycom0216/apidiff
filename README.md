# ApiDiff

OpenAPI 두 버전(JSON)을 비교해 **하위 호환을 깨는 변경(breaking change)** 을 찾아 `BREAKING / NON_BREAKING / INFO`로 분류합니다. Python 표준 라이브러리만 사용하고, 파일만 읽습니다(네트워크·DB 접속 없음).

## 실행
```bash
cd apidiff
set PYTHONPATH=src            # PowerShell: $env:PYTHONPATH="src"
python -m apidiff compare samples/shop_v1.json samples/shop_v2.json
python -m apidiff compare samples/notify_v1.json samples/notify_v2.json --format json --fail-on breaking
python -m unittest discover -s tests
```

| 옵션 | 설명 |
|---|---|
| `--format md\|json` | 리포트 형식 (기본 md) |
| `--fail-on breaking\|non_breaking\|info\|none` | 해당 심각도 이상이 있으면 종료 코드 1 (기본 none) |

종료 코드: `0` 정상 · `1` `--fail-on` 기준 이상 변경 발견 · `2` 입력 오류(파일 없음, JSON 오류, OpenAPI 아님)

## 규칙
| ID | 변경 | 심각도 |
|---|---|---|
| AD001 | 엔드포인트(path) 삭제 | BREAKING |
| AD002 | 메서드 삭제 | BREAKING |
| AD003 | 엔드포인트·메서드 추가 | NON_BREAKING |
| AD004 | 파라미터 추가 | 필수 BREAKING / 선택 NON_BREAKING |
| AD005 | 파라미터 삭제 | INFO |
| AD006 | 파라미터 선택↔필수 | 필수화 BREAKING / 선택화 NON_BREAKING |
| AD007 | 타입 변경 | BREAKING (요청의 integer→number만 NON_BREAKING) |
| AD008 | 요청 필드 추가·필수화 | 필수 BREAKING / 선택 NON_BREAKING |
| AD009 | 요청 필드 삭제 | INFO |
| AD010 | 응답 필드 삭제 | BREAKING |
| AD011 | 응답 필드 추가 | NON_BREAKING |
| AD012 | 응답 필드 필수↔선택 | 선택화 BREAKING / 필수화 NON_BREAKING |
| AD013 | enum 변경 | 요청: 삭제 BREAKING·추가 NON_BREAKING / 응답: 삭제 NON_BREAKING·추가 INFO |
| AD014 | 응답 상태코드 | 2xx 삭제 BREAKING / 그 외 삭제 INFO / 추가 NON_BREAKING |
| AD015 | 요청 본문 존재·필수 여부 | 필수화·필수 본문 추가 BREAKING |
| AD016 | 비교 불가($ref 미해석 등) | INFO |

## 구조
```
src/apidiff/   loader · differ · report · cli
samples/       shop_v1/v2 (주문), notify_v1/v2 (알림, 순환 스키마 포함) — 모두 직접 만든 가상 명세
tests/         unittest 39개
docs/          요구사항 분석서·명세서, 개발일정표, 포트폴리오, 순서도, 데이터 정의서
```

## 한계
- `application/json` 본문만 비교합니다. 다른 미디어 타입은 비교하지 않습니다.
- `$ref`는 로컬 `#/components/schemas/*`만 해석합니다. 그 외는 AD016(INFO)으로 알리고 건너뜁니다. 파라미터 `$ref`도 마찬가지입니다.
- `allOf/oneOf/anyOf`, `nullable`, `additionalProperties`, 길이·범위 같은 제약(min/max 등)은 비교하지 않습니다.
- 공유 스키마를 여러 곳에서 쓰면 사용 위치마다 같은 변경이 반복해서 나옵니다(샘플 shop: 응답 필드 관련 변경 10건이 5쌍으로 중복).
- 심각도는 일반적인 호환성 관례에 따른 휴리스틱이라, 서비스 정책에 따라 다를 수 있습니다(예: 파라미터 삭제는 INFO).
- JSON만 읽습니다(YAML 미지원).

문서는 [docs/](docs/)를 참고하세요.
