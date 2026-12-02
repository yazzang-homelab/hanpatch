# hanpatch

게임 ROM 한글화(현지화) 파이프라인. 타이틀의 텍스트를 추출하고, 손에 있는 아무 모델로든
번역한 다음, **기계가 결과의 일관성을 증명하기 전까지 패치 빌드를 거부한다.**

레퍼런스 구현: *Crimson Shroud* (3DS) 한국어 패치 전체 — 문자열 3262개, 문자열마다
독립 심판 2명, 바이트 단위로 동일하게 재생성되는 빌드.

English: [README.en.md](README.en.md)

## 별 하나

이 도구는 무료이고 후원도 없다. 받는 값은 GitHub 별 하나뿐이다:
<https://github.com/yazzang-homelab/hanpatch>

설치 후 처음 실행하면 CLI가 한 번 물어보고, 대답하지 않으면 5회 실행마다 다시 묻는다.
누른 것을 확인할 방법이 없으니 `s`(이미 눌렀음)는 말 그대로 믿고 기록만 남긴다.
조용히 쓰려면 `HANPATCH_NO_STAR=1`, CI·파이프·크론에서는 애초에 묻지 않고 한 줄만 남긴다.
어떤 경우에도 빌드를 막지 않고 종료 코드를 바꾸지 않는다.

```bash
pip install -e .
hanpatch init --title "My Game" --adapter my_game --profile profiles/my_game.json
hanpatch extract && hanpatch fonts
hanpatch translate --family dialogue --workers 4
hanpatch qa --judges 2 --workers 4
hanpatch build && hanpatch verify
```

## 왜 프롬프트 개선이 아니라 게이트인가

게임 스크립트의 기계 번역은 눈으로 몇 줄 훑어봐서는 절대 안 보이는 방식으로 깨진다.
등장인물 이름이 500줄에 걸쳐 세 가지로 표기되고, 1페이지에서는 들어가던 줄이 3페이지에서
넘치고, `<player>` 태그가 조용히 사라지고, 심판이 자기가 만든 출력을 자기가 통과시킨다.
프롬프트로는 하나도 고쳐지지 않는다. 유일하게 통하는 방법은 각 실패 유형이 기계적으로
배제될 때까지 빌드 자체를 불가능하게 만드는 것이다.

모든 검사는 실제로 배포되는 산출물에서 주장을 다시 유도한다. 건너뛸 수 있는 게이트는
게이트가 아니므로 `--force` 같은 것은 없다.

## 게이트 순서

| # | 게이트 | 걸러내는 것 |
|---|--------|-------------|
| 1 | `glossary` | 고유명사가 두 가지로 표기된 경우, UI 라벨 표기를 산문에까지 강제한 경우 |
| 2 | `capacity` | 해당 레이아웃 그룹이 실제로 렌더한 가장 넓은 페이지보다 긴 텍스트 |
| 3 | `materialize` | 규칙으로 생성한 행이 자기 검증기를 통과하지 못한 경우 |
| 4 | `audit` | 미번역 행, 태그 손상, 말투(register) 이탈, 의미 중복 |
| 5 | `manifest` | 아무것도 거르지 않음 — 배포 대상 문자열 전체를 하나의 다이제스트로 봉인 |
| 6 | `qagate` | **바로 그 원문·번역 쌍에 대해** 독립 심판 N명의 통과 기록이 없는 항목 |

이후 패커는 한 바이트라도 쓰기 전에 QA 검증을 프로세스 내에서 다시 수행한다. 승인 토큰은
편의 장치일 뿐이고 권위는 갓 수행한 재검증에 있으므로, 매니페스트와 토큰을 함께 손봐도
빌드는 실패한다.

## 단계별 QA (신규 타이틀 옵트인)

게이트 보고서는 게이트가 통과했다고 말한다. 그 통과가 릴리스의 어느 단계를 뒷받침하는지,
무엇이 아직 증명되지 않았는지는 말하지 않는다. 초록색 게이트 실행을 "패치가 검증됐다"로
읽는 것이 이 원장이 막으려는 오독이다.

프로필에 `qa_upgrade`를 선언하면 8개 단계 토큰이 따로 기록된다.

| 토큰 | 무엇이 증명하나 |
|---|---|
| `SOURCE_QA` | glossary·audit·qagate |
| `STATIC_BINARY_QA` | capacity·materialize·manifest, 그리고 선언됐다면 바이트 소유권 |
| `RC_BUILD` / `RC_READBACK_QA` | 빌드와 `pipeline.verify` + 어댑터 |
| `RUNTIME_SMOKE` | 제출된 실행 증거 (없으면 `NOT_RUN`) |
| `CANONICAL_PROMOTION` | 사람의 승격 결정 — 자동으로 채워지지 않는다 |
| `PATCH_PACKAGE` / `RELEASE` | `release.create` / `channel.publish` |

세 가지 규칙이 형태를 정한다.

**기존 권위는 매핑이지 재구현이 아니다.** 대부분의 토큰은 이미 출하 중인 코드가 증명한다.
그 행들은 `mapping_only`로 표시되고, 각 함수가 **판단을 내린 뒤** 원장에 보고한다. 원장은
제2의 승인·패키징·배포 권위가 되지 않으며, 그럴 수 있는 동사를 노출하지 않음을 테스트가
단언한다.

**파이프라인 성공은 8개 통과가 아니다.** 게이트 하나가 토큰 하나를 움직인다. "실행이 끝났으니
전부 초록" 경로는 의도적으로 없다. 정적 검사가 세울 수 없는 두 토큰 — 런타임 스모크와 정본
승격 — 이 바로 그런 경로가 가장 탐나는 자리이기 때문이다. 정적 검사가 전부 통과해도 둘은
`NOT_RUN`으로 남는다.

**첫 실패가 이후 주장을 막는다.** 실패한 토큰은 이후 전부를 실패 토큰 이름과 함께
`NOT_RUN`으로 되돌린다. `hanpatch build`와 `hanpatch verify`가 별개 명령이라 별도 프로세스가
앞선 실패를 모른 채 통과를 기록할 수 있는데, 원장이 그것을 거부한다.

원장은 `manifest.json`의 형제 파일이다. 안에 넣으면 `RULESET`이 올라가고 이미 출하된 봉인이
전부 무효가 된다. 결과는 `hanpatch stages`로 읽는다 — 실행되지 않은 토큰의 사유까지 찍는다.

선언이 없는 타이틀은 원장 코드가 한 줄도 돌지 않고 사이드카도 생기지 않는다. 기존 3타이틀은
프로필을 한 바이트도 바꾸지 않았다.

## 신규 타이틀이 선언하는 것

전부 옵트인이고, 아무것도 선언하지 않으면 기존 동작 그대로다. 다섯 개가 있고 서로를
요구하지 않는다.

| 선언 | 위치 | 없을 때 |
|---|---|---|
| `qa_upgrade: {schema_version: 1}` | 프로필 | 원장·사이드카·호출 없음 |
| `write_plan(rom, entries)` | 어댑터 메서드 | 바이트 소유권 미검사, 원장이 그 사실을 기록 |
| `voice_contract` + `voice_authority` | 프로필 | 말투 게이트가 `NOT_DECLARED`로 통과 |
| `runtime_evidence` | 프로필 (경로 또는 경로 목록) | `RUNTIME_SMOKE`가 `NOT_RUN` |
| `source_lang` / `target_lang` | 프로필 | `hostrows`가 명령줄에서 축을 요구 |

`qa_upgrade`만 나머지를 여는 조건이고, 나머지는 독립이다. 말투 계약 없이 바이트 소유권만
쓰거나, 쓰기 계획 없이 실행 증거만 제출할 수 있다.

## Ghidra 정적 역공학

`hanpatch ghidra analyze --help`와 `hanpatch ghidra verify --help`로 실행·증거 검증
인자를 확인한다. `python -m hanpatch.ghidra`도 같은 구현을 사용한다. Ghidra 설치는
별도로 준비해야 하며 이 명령은 설치하거나 ROM을 패치하지 않는다.

이 도구는 `krpatch` 트랙 1~4의 공용 조사 수단이다. 압축 해제 함수, 문자열 참조,
글리프 셀 계산과 자산 소비 경로를 조사하되 파서·주입기는 기존 플랫폼/어댑터에 구현한다.
CPU 지원만으로 콘솔 로더나 뱅크·오버레이의 정확성이 보장되지는 않는다.

분석 입력과 원본 ROM의 해시를 결속하고, 결과 검증 시 다시 읽어 대조한다. 두 파일의
해시 결속은 해당 멤버가 그 ROM에서 올바르게 추출되었다는 증명이 아니므로, 추출 경로와
무수정 왕복은 기존 컨테이너 검증에서 별도로 확인해야 한다. 디컴파일·정적 참조는 조사
근거이지 실제 소비 증거가 아니다. 결과에 담긴 주소는 파일 오프셋으로 추정하지 않는다.

정적 결과를 `runtime_evidence`로 제출하거나 `RUNTIME_SMOKE`·그래픽·말투 게이트의
PASS로 승격하지 않는다. 후보 함수·주소는 에뮬레이터에서 저장→적재→선택→표시를
추적하는 출발점이다. 해시 검증은 변조 탐지용 체크섬이며 서명이나 진실성 판정이 아니다.

### GBC 뱅크 인식 코드 위치 어댑터

GhidraBoy가 설치된 Ghidra에서 다음 명령으로 명시적인 코드 위치를 가져온다.
`--adapter gbc`가 SM83·compiler·GameBoyLoader를 선택하며, 다른 설정으로 조용히 대체하지 않는다.
이 경로는 원본 전체 ROM을 입력으로 사용한다.

```sh
hanpatch ghidra analyze --ghidra-home "$GHIDRA_HOME" --adapter gbc \
  --source-rom game.gbc --input game.gbc --member whole-rom \
  --locations locations.json --out analysis-gbc
hanpatch ghidra verify --out analysis-gbc --source-rom game.gbc \
  --input game.gbc --locations locations.json
```

`locations.json`은 `schema_version: 1`, `kind: "code_locations"`, `platform: "gbc"`,
실제 ROM의 `source_sha256`, `provenance`, `locations` 배열을 갖는다. 각 행은 고유 `id`,
정수 `bank`, 정수 CPU 주소 `pc`, 정확히 한 명령의 소문자 hex `bytes`를 선언한다.
`id`는 `[A-Za-z_][A-Za-z0-9_]{0,63}`, `source_sha256`은 소문자 64자리 hex다.
`provenance`는 `declared`(기존 분석자가 선언한 위치) 또는 `observed`(제출자가 관측했다고
주장하는 위치)다. `observed`라는 단어만으로 실행이 입증되지는 않으며 수집 원본은 별도로
보존해야 한다. 프레임 표본 사이에 호출 관계를 만들어내거나 bank를 추측해서는 안 된다.

어댑터는 헤더·ROM 크기·해시·뱅크 범위·윈도 경계·원본 명령 바이트를 검사한다.
Ghidra 가져오기는 메모리 블록 전체 바이트까지 대조하며, 잘못된 매핑이나 기존 데이터와의
충돌을 지우고 진행하지 않는다. 동일한 CPU 주소의 다른 뱅크는 별도 코드 위치다.
MBC5의 ROMX bank 0과 MBC1의 지원되는 ROM0 재매핑은 별도 오버레이로 보존한다.
RAM 실행·알 수 없는 뱅크·미지원 mapper는 거부한다. 이 기능은 **명시된 위치의 가져오기**이며
라이브 추적 수집기나 MBC 상태의 자동 추론기가 아니다. 모든 GBC 게임의 코드가 자동으로
발견된다는 주장을 하지 않는다.

결속 사이드카는 `static_analysis_binding` v2다. 외부 위치 문서·정규화 계획·어댑터 코드·
Java importer·가져오기 영수증을 함께 결속한다. 이전 v1 사이드카는 새 검증기가 거부한다.
기존 증거를 고쳐 승격하지 말고 새 출력 디렉터리에 다시 분석한다.

다른 플랫폼은 `hanpatch/ghidra_adapters/`에 `ADAPTER_VERSION`, `PROCESSOR`, `COMPILER`,
`LOADER`, `prepare(rom, document)`를 가진 모듈과 해당 테스트를 추가하고 `get_adapter`
레지스트리에 등록한다. `prepare`는 ROM 바이트로 재도출한 `code_location_plan`을 반환한다.
CPU·mapper 규칙은 그 모듈에만 두며, 공통 실행기와 Java importer에 플랫폼 분기를 추가하지
않는다. 미등록 플랫폼에는 generic fallback이 없다.

## 구조

```
hanpatch/config.py       프로젝트 + 타이틀 프로파일 해석
hanpatch/adapter.py      extract/inject/verify 계약
hanpatch/pipeline.py     fail-closed 게이트 러너
hanpatch/*.py            용어집, 번역, 레이아웃, 감사, 매니페스트, QA
hanpatch/platforms/      컨테이너 계층 (threeds: CIA/NCCH/RomFS/BCFNT/BLZ)
hanpatch/formats/        메시지·아카이브 리더
hanpatch/adapters/       타이틀당 모듈 하나
profiles/                타이틀당 JSON 하나: 마크업, 용어, 예산, 폰트
```

코어는 ROM을 읽지 않는다. 어댑터는 표현(문장)을 결정하지 않는다 — 어댑터가 표현 관련
모듈을 import하면 테스트 스위트가 실패시킨다. 타이틀 추가는 프로파일 하나 + 어댑터 하나이고
그 외에는 아무것도 바뀌지 않는다. 플랫폼 추가는 디렉터리 하나다.

## 실제로 재사용 가능한 범위

**타이틀·플랫폼 무관.** 용어집/스코프 모델, 레이아웃 용량 유도, 태그 골격 보존, 프로바이더
로테이션이 붙은 샤드 단위 재개 가능 번역, 감사 게이트, 봉인 매니페스트, 해시로 묶인 예외
승인(waiver)을 갖춘 다중 심판 QA 패널, 스크립트북 생성기. 이 중 어느 것도 ROM이 무엇인지
모른다.

**3DS 타이틀.** 컨테이너 계층 전체: CIA, CCI/`.3ds` 카트리지 덤프, 순수 NCCH; 문서화된 모든
NCCH 암호화 방식(0, 1, 10, 11), fixed/zero 키, seed 암호화, 타이틀 키로 암호화된 콘텐츠;
IVFC RomFS 읽기 및 재빌드; NCSD 파티션 재빌드; BLZ; RGBA4444 셰이딩 의미를 올바르게 처리하는
BCFNT.

키 소재는 절대 동봉되지 않는다. `boot9.bin`, `keys.txt`, `seeddb.bin`을 직접 넣으면
`hanpatch keys`가 어떤 슬롯이 존재하는지 정확히 알려준다. 암호화 방식 0을 쓰는 타이틀은
아무것도 필요 없다. 유도된 모든 키는 섹션을 실제로 복호화해 매직을 확인하는 방식으로
검증되므로, 슬롯이 틀리면 쓰레기 데이터가 나오는 대신 큰 소리로 실패한다.

**타이틀별로 직접 해야 하는 것.** 메시지/아카이브 포맷과 프로파일. *Crimson Shroud*의 경우
어댑터 250줄과 JSON 파일 하나다.

## 설치와 사전 준비

Python 3.9 이상, `pycryptodome`, `pillow`.

```bash
git clone https://github.com/yazzang-homelab/hanpatch
cd hanpatch && pip install -e .
```

번역과 심판에는 모델 엔드포인트가 필요하다. OpenAI 호환 base URL이면 무료 티어를 포함해
무엇이든 동작한다. 엔드포인트 목록은 `hanpatch/providers.py`의 `ENDPOINTS`에 정의하고,
API 키는 환경변수 또는 dotenv 파일에서 읽는다. 기본 탐색 위치는 `~/.hanpatch/env`, `~/.env`
이며 `HANPATCH_ENV`에 경로를 `:`로 이어 붙여 바꿀 수 있다. 키를 소스에 적어 넣지 말 것.

3DS 컨테이너가 암호화되어 있으면 키 소재를 아래 순서로 찾는다.

1. `$HANPATCH_KEYS` (경로 또는 `:`로 이은 경로 목록)
2. `<프로젝트>/keys/`, `~/.hanpatch/keys/`
3. 개별 환경변수 (`HANPATCH_KEY_slot0x25KeyX` 등)

인식하는 파일은 `boot9.bin`(또는 `boot9_prot.bin`), `keys.txt`/`aes_keys.txt`,
`seeddb.bin`, `encTitleKeys.bin`이다. 준비 상태는 `hanpatch keys`로 확인한다.

## 작업 순서

프로젝트는 `hanpatch.json`을 가진 디렉터리 하나다. 프로젝트 루트는 `$HANPATCH_PROJECT` →
`hanpatch.json`을 가진 가장 가까운 상위 디렉터리 → 현재 디렉터리 순으로 해석된다.

```bash
hanpatch init --title "My Game" --adapter my_game \
              --profile profiles/my_game.json --rom game.cia --target ko
hanpatch info                       # 프로젝트/어댑터 상태 확인
hanpatch keys                       # 로드된 키 슬롯 확인 (3DS 암호화 타이틀)

hanpatch extract                    # ROM -> work/text_src.json + extracted/
hanpatch fonts                      # 대상 언어 폰트 빌드 (폭 측정 기준이 된다)

hanpatch translate --family dialogue --workers 4
hanpatch qa --judges 2 --workers 4   # 독립 심판 패널 충원
hanpatch gates                       # 게이트 전부 실행 후 매니페스트 봉인

hanpatch build --out dist/patched.cia
hanpatch verify                      # 빌드된 ROM을 다시 읽어 검증
hanpatch stages                      # 단계별 QA 원장 (옵트인 타이틀)
hanpatch hostrows                    # 봉인된 텍스트를 말투 검수용 행으로 내보낸다
hanpatch book --out build/scriptbook  # 대역 스크립트북 디렉터리 (검수용, 기본값 build/scriptbook)

hanpatch feedback index               # 대본 전체를 검색 색인에 넣는다 (부분 일치)
hanpatch feedback serve --admin-port 8121   # 독자 피드백 API + 루프백 처리 화면
hanpatch feedback apply ORD --fixes f.json  # 사람이 승인한 지시서만 반영
```

독자가 이상한 번역을 대사마다 지적하게 하고, 그 지적을 사람이 승인한 수정 지시서로만
번역에 반영하는 경로는 [docs/feedback.md](docs/feedback.md) 에 있다. 에이전트가 독자
의견을 읽고 자율로 번역을 고치는 경로는 없다.

`hanpatch all`은 `fonts + gates + build + verify`를 한 번에 돌린다. `translate`는 재개
가능하므로 중단해도 다시 실행하면 남은 샤드만 처리한다. 검증에 실패한 행을 다시 돌릴 때는
`--refail`, QA에서 떨어진 행을 다시 돌릴 때는 `--qafail`을 쓴다.

주요 산출물 경로:

```
work/text_src.json          추출된 원문 {family: [{key, en, jp?, note?}, ...]}
work/<lang>/manifest.json   봉인된 매니페스트 {"digest": ..., "entries": {...}}
extracted/                  재빌드 재료 (원본 컨테이너, 원본 폰트)
dist/                       빌드된 ROM, 릴리스 번들
```

## 새 타이틀 추가하기

프로파일 JSON 하나와 어댑터 모듈 하나면 된다.

프로파일에는 그 타이틀의 마크업 문법(`tag_pattern`, `hard_break`, `page_break`,
`movable_tags`, `control_tags`), 용어집 스코프(`name_keys`, `terms`, `ui_only_families`,
`ui_only_terms`, `hard_families`), 레이아웃 예산(`budget`, `capacity`, 그리고
줄바꿈이 없는 행을 엔진이 직접 배치하는지를 밝히는 `engine_wraps` — 기본값은
없다. 선언하지 않으면 레이아웃 게이트가 그 행을 아예 측정하지 않는지 알 수
없으므로 파이프라인이 멈춘다),
측정에 쓸 폰트(`font_src`, `font_out`), 문체(`style`, `register`), 번역 제외 규칙
(`skip_families`, `skip_key_patterns`, `skip_value_patterns`)을 적는다.

어댑터는 `hanpatch/adapters/`에 모듈로 넣고 `@register('이름')`으로 등록한 뒤
`hanpatch.json`의 `"adapter"`에서 그 이름을 고른다. 구현할 연산은 세 개다.

- `extract(rom)` → `work/text_src.json`을 쓰고, 이후 단계가 필요한 것(측정용 폰트, 재빌드용
  원본 컨테이너)을 `extracted/`에 남긴다.
- `inject(entries, rom, out)` → 패치된 ROM을 쓴다. `entries`는 항상 봉인된 매니페스트에서
  오고, 작업 중인 번역 메모리에서 오지 않는다.
- `verify(rom, entries)` → 빌드된 ROM을 다시 읽어 모든 항목이 살아남았음을 증명한다. 문제
  문자열 목록을 반환하며 비어 있으면 정상이다.

선택 훅으로 `build_fonts()`, `font_paths()`, `write_plan(rom, entries)`가 있다.

`write_plan`은 어댑터가 **자기가 쓸 바이트를 미리 선언**하는 훅이다. `verify`가 "선언한
글자가 살아남았나"를 묻는다면, 이쪽은 "선언하지 않은 바이트를 건드리지 않았나"를 묻는다.
둘은 겹치지 않는다 — 글자를 전부 정확히 넣고 예약 헤더 바이트 하나를 뭉갠 빌드는 `verify`가
깨끗하다고 답한다. 반환값이 `None`이면 이 검사는 돌지 않고, **돌지 않았다는 사실이 원장에
기록된다**.

## 훔쳐 갈 만한 아이디어

- **용량은 추측하지 않고 측정한다.** 한 레이아웃 그룹에서 원본이 실제로 렌더한 가장 넓은
  페이지가 증명된 한계다. 숫자를 접어 `family/key-shape`로 묶으므로 `system/treasure`는
  자기 자신의 한 줄로 한계가 정해진다.
- **줄바꿈은 새로 발명하지 말고 스크립트가 하던 대로 재현한다.** 어떤 태그가 줄을 바꾸는지는
  타이틀별 사실이다(`hard_break`, 비어 있을 수도 있다 — Crimson Shroud의 `<br>`은 메시지를
  진행시킬 뿐이다). 스크립트가 새 줄을 원하는 지점에서는 제어 태그 직후에 줄바꿈을 넣는데,
  그 위치는 레이아웃이므로 번역문에 그대로 이식하고 문장 중간의 줄바꿈만 재배치한다. 하나를
  접어 없애면 두 문장이 한 줄로 합쳐져 화면 밖으로 밀려난다.
- **용어집은 스코프를 가진다.** `Dead`, `Key`, `Cure`는 UI 라벨로는 강제 대상이지만 산문에서는
  평범한 단어이므로 강제 금지다.
- **런타임에 치환되는 이름 뒤의 조사는 모델에게 맡기지 않고 결정론으로 정한다.** `{HERO}`나
  `{I_NAME}` 뒤에서는 조사가 맞춰야 할 음절이 엔진이 그릴 때까지 존재하지 않는다. 배포
  코퍼스 실측: 치환 토큰 바로 뒤에 조사가 붙은 행이 2416개이고 전부 모델이 추측한 것이었다
  (`는` 1084 대 `은` 500, `가` 364 대 `이` 121). 그 절반은 누군가의 화면에서 `아루스은`이
  된다. 병기 표기를 손으로 쓴 506행은 다시 네 가지 모양으로 갈려 있었다. `josa.auto`가 전부
  결정한다 — 토큰의 렌더링이 고정이라고 프로파일이 선언한 경우(`substitution_values`,
  플레이어가 바꿀 수 없는 파티원)는 한 형태로 확정하고, 아니면 `은(는)` / `(으)로`를 하나의
  정해진 모양으로 쓰고, 병기할 수 없는 조사(`이었다`/`였다`)는 거절해서 문장을 다시 쓰게
  한다. `placeholder_text`는 근거가 아니다 — 대본집 검색용 예시 렌더링이고 `{HERO}` 항목은
  플레이어가 바꿔 버릴 기본 이름이다. 엔진 쪽 런타임 조사 훅이 생긴다면 교체되는 지점은
  `josa.resolve()` 하나이며, 이 빌드에는 그 훅이 없으므로 실제로 배포되는 것은 병기다.
- **단어 중간에서 줄을 넘기지 않고, 줄 첫머리에 딸린 부호를 남기지 않는다.** 줄바꿈은 단위
  사이에서만 일어나고, 단위는 공백 없이 붙어 있는 것 전부다 — 치환 토큰과 그에 붙은 조사는
  함께 움직인다. 그 전에는 배포본 58행이 이름을 줄 끝에 두고 다음 줄을 조사로 열었고(화면에
  `아루스`가 찍힌 뒤 다음 줄이 `에게`로 시작한다), 116행은 줄을 문장부호로 열었다. 상자보다
  넓은 단어는 쪼개지 않고 거절한다 — 예전 폴백 경로는 글자 단위로 끊으면서 문제를 하나도
  보고하지 않았다.
- **일본어 문장부호는 변환하고, 문장은 두 번 끝내지 않는다.** 쿠텐 `。`는 `.`, 토우텐 `、`은
  `,`, 전각 물결표는 `~`로 바꾼 다음, 이미 `…`·`!`·`?`·`~`로 끝난 문장 뒤에 남은 종지부를
  지운다. 실측: 배포본 7795행이 `….`, 470행이 `~.`를 담고 있었고(합 7905행) 전부 이
  파이프라인이 `……。`·`～。`를 스스로 변환해 만든 것이다. 원문이 일본어일 때만 적용한다 —
  참조 타이틀은 전각 문장부호를 내적 대화 장치로 일부러 쓴다. 닫는 부호 앞의 공백은 부호와
  함께 지운다 — 공백에서 줄을 나누는 래퍼에게 ` ……`는 다음 줄 첫머리로 보내라는 뜻이 된다.
- **정규화만 하는 게이트는 실패할 수 없으므로, audit이 봉인본을 자기 규칙과 대조한다.**
  `translate.check`는 수정된 문자열을 돌려준다. audit은 그 반환값을 버리고 문제 목록만 보고
  있었으므로, 봉인 이후에 추가된 규칙은 코퍼스를 전부 정상이라고 보고하는 동안 ROM은 빌드가
  동의하지 않는 텍스트를 실어 나갔다. 이제 봉인된 값은 지금 규칙이 그 값에서 만들어 내는
  결과와 같아야 하며(`normalisation-drift`), 규칙이 바뀌면 매니페스트 `RULESET`을 올려 예전
  봉인을 패키징할 수 없게 한다.
- **심판은 둘이고, 생산자는 자기 출력을 심판할 수 없다.** 심판 하나면 상관된 거짓 음성이
  발생한다 — 그 심판이 통과시킨 문자열 5개를 표본 조사했더니 실제 결함이 4개 있었다.
- **판정은 구조화해서 읽고 키워드로 냄새 맡지 않는다.** 형식이 깨진 판정은 버려서 그 행이
  pending으로 남아 프로바이더를 교체해 다시 돌게 하고, 억지로 통과로 합성하지 않는다.
- **예외 승인은 해시에 묶인다** — `sha1(원문 + '\0' + 배포 텍스트)`. 어느 쪽이든 수정하면
  승인이 만료되어 빌드를 막는다.
- **글리프의 권위는 패킹된 폰트**이며, ROM에서 다시 읽어낸 것이다. 유니코드 범위가 아니다.
- **바이너리 포맷은 쓰기 전에 측정한다.** 3DS 폰트 시트는 RGBA4444이고 `A`가 커버리지,
  `RGB`는 텍스트 색과 곱해지는 셰이딩 마스크다. 순진하게 `255 - coverage`로 하면 글리프가
  까맣게 뭉치고 테두리만 밝아진다 — PNG로 보면 괜찮지만 실기에서는 읽을 수 없다.

## 테스트

```bash
python3 tests/test_gates.py                                    # 로직만
HANPATCH_PROJECT=/path/to/project python3 tests/test_gates.py  # + 코퍼스 케이스
python3 tests/test_containers.py                               # 암호/컨테이너/델타
```

단계별 QA 관련 스위트는 따로 있다.

```
python3 tests/test_stage_ledger.py            # 8단계 토큰과 실패 불변식
python3 tests/test_expected_write.py          # 바이트 소유권 네 가지 거부
python3 tests/test_runtime_evidence.py        # 증거 형식 강제, 내용 불간섭
python3 tests/test_voice_gate.py              # 말투 게이트 옵트인
python3 tests/test_interop.py                 # 언어 축 결속
python3 tests/test_upgrade_fixtures.py        # 합성 픽스처 2계열
python3 tests/test_upgrade_e2e.py             # ROM 없는 통합
python3 tests/test_layering.py                # AST 계층 검사
python3 tests/test_docs_claims.py             # 문서 주장이 실재 기호를 가리키는지
```

픽스처 두 계열(고정 레코드형·인덱스 아카이브형)은 **ROM 없이** 돌아간다. 골든 바이트열이
테스트에 리터럴로 박혀 있어 writer와 parser가 같은 버그를 공유해도 서로 합의로 숨을 수 없다.
변조 케이스마다 *어느 단계가* 잡는지까지 단언한다 — 예약 바이트 훼손은 바이트 소유권이 잡고
stale CRC는 구조 파서가 잡는다. 엉뚱한 단계가 잡으면 잡아야 할 단계가 일을 안 하는 것이다.

각 케이스는 과거에 실제로 통과해버린 적이 있는 구체적인 공격이다. 전각 라틴 문자 오염, 제어
태그 순서 뒤바뀜, 제어 구간 밖으로 텍스트 이동, 용량 초과, 용어 이탈, 샤드 경쟁, 매니페스트
위조, 심판 ID 위장, 다른 키의 예외 승인 재사용, 매니페스트와 토큰 동시 수정.

컨테이너 스위트는 암호 입력을 스스로 합성한다 — 자기가 고른 타이틀 키를 자기가 만든 공용 키로
감싼다 — 따라서 CBC/IV 배치, 공용 키 탐색, 부트ROM 앵커 스캔, seed 유도가 실제 키 소재 없이도
전부 커버된다. 이 스위트는 실제 버그를 잡았다: 키 스크램블러의 덧셈이 127번 비트를 넘어
자리올림될 수 있는데, 마스킹하지 않은 합을 회전시키면 그 자리올림이 다시 접혀 들어와 서로
다른 KeyY 값이 하나의 키로 붕괴했다.

## 스킬

`skills/hanpatch/`는 에이전트 스킬(Claude Code / GJC 포맷)로, 원칙, 어댑터 계약, QA 패널
설계, 3DS 포맷 노트를 담고 있다. `~/.claude/skills/` 또는 `~/.gjc/skills/`로 복사해서 쓴다.

## 범위와 한계 (솔직하게)

- 어떤 게이트도 게임을 직접 플레이하는 것을 대신하지 못한다. 레이아웃은 폰트 메트릭 기준으로
  검사하며 실제 렌더러로 검사하지 않는다.
- 하나의 제어 구간 안에서 두 문자열의 텍스트가 서로 바뀐 경우는 구조적으로 탐지할 수 없다.
- JSON 산출물은 무결성 검사 대상이며 서명 대상은 아니다. 위협 모델은 우발적 손상과 모델
  오류이고, 악의적인 로컬 편집자는 아니다.
- 심판/생산자 분리는 출처 로깅이 도입되기 전에 번역된 행에 대해서는 최선 노력 수준이다.
- **재빌드된 산출물의 RSA 서명은 구조적으로 무효다.** 개인키가 없으므로 NCSD/NCCH 서명은
  원본에서 그대로 복사되지만, 그 서명이 덮는 헤더 필드(미디어 크기, 파티션 테이블, 섹션
  오프셋, 슈퍼블록 해시)는 다시 쓰인다. 즉 **소매 상태의 콘솔은 이 산출물을 로드하지
  않는다** — 서명 검사를 우회하는 환경(sighax/boot9strap 계열 CFW)이 필요하다. 이
  파이프라인의 모든 검사가 초록이어도 이 사실은 변하지 않는다. 실기 확인에서 부팅이나 설치가
  실패하면 번역이나 컨테이너보다 먼저 이 조건을 확인해야 한다. 예외는 무손질 라운드트립처럼
  재빌드가 원본과 **바이트 동일**한 경우뿐이며, 그때는 원본과 구별되지 않으므로 서명도
  그대로 유효하다.

## 배포

`hanpatch release`는 당신의 번역물 — 봉인된 매니페스트, 빌드된 폰트, 프로파일 — 을 묶고,
받는 사람이 자기 ROM에 적용한다.

```bash
hanpatch release --out "MyPatch.hpk"        # 레퍼런스 타이틀 기준 0.34 MB
hanpatch apply "MyPatch.hpk" --rom their.cia
```

번들은 기대 입력 해시와 출력 해시를 기록하므로, 적용하면 원작자의 빌드를 바이트 단위로
재현하거나 아니면 재현되지 않았다고 말해준다. 레퍼런스 타이틀 실측: 340 KB 번들이 249 MB
ROM을 4초 만에 원작자와 동일한 sha256으로 재구성한다.

순수 바이너리 델타도 있다(`hanpatch delta`, xdelta3 또는 의존성 없는 애플라이어가 딸린 내장
블록 포맷). 다만 CTR 암호화 컨테이너에는 잘못된 도구다. 키스트림이 위치 의존적이라 한 바이트만
밀려도 이후 모든 매치가 파괴된다. 두 백엔드 모두 레퍼런스 타이틀에서 전체 ROM의 약 82% 크기가
나온다. 번들을 쓸 것.

### 업데이트 채널

손으로 복사된 파일은 썩는다. 3월에 받아 간 사람은 3월 텍스트의 오역이 고쳐졌다는 사실을
알 방법이 없다. `hanpatch publish`는 번들을 정적 디렉터리에 발표하고, 받는 쪽은
`hanpatch update`나 의존성 없는 `hpk-update.py` 한 파일로 갱신을 가져간다.

```bash
# 배포하는 쪽 — 서버가 아니라 디렉터리다
hanpatch publish "dist/MyPatch.hpk" --root /srv/hpk \
    --url-base https://krpatch.duckdns.org/hpk/

# 받는 쪽
hanpatch update --dir ~/patches       # 바뀐 것만 받는다
hanpatch update --check               # 받지 않고 확인만, 갱신이 있으면 종료 코드 10
python3 hpk-update.py --dir ~/patches # hanpatch 설치 없이도 같은 일
```

`index.json`은 발표된 사이드카 파일들로부터 **파생된다** — 잃을 데이터베이스가 없고,
서빙하는 디렉터리만으로 재생성된다. 번들은 버전이 박힌 이름으로만 발표되고 덮어쓰기는
거부되므로(`immutable`), 미러는 멍청한 복사로 충분하다. 클라이언트는 채널을 "무엇이
있는지"에 대해서만 신뢰한다. 모든 다운로드는 발표된 크기와 SHA-256으로 검증하며,
어긋난 파일은 설치하지 않고 지운다. 그래서 업데이트 도구는 터미널에 붙여 넣는 스크립트
한 개일 수 있다.

레퍼런스 채널: <https://krpatch.duckdns.org/hpk/>

### 실기(Luma3DS) LayeredFS

카트리지는 다시 쓸 수 없고, 재빌드한 NCSD는 자기 서명이 덮는 헤더를 다시 쓰므로
소매 상태 콘솔이 거부한다. 실기로 가는 길은 반대쪽이다 — Luma3DS의 game patching이
RomFS 읽기를 SD 카드로 돌리고, 실행 코드는 `code.ips`로 고친다. 카트는 그대로 두고
바뀐 것만 SD에 올린다.

```bash
hanpatch luma MyPatch.hpk --rom /경로/내ROM.3ds --out /media/SDCARD \
    --verify-rom "재빌드한 ROM.3ds"     # 팩의 모든 파일을 ROM 안 RomFS와 대조
```

DQ7 실측: RomFS 교체 379개 파일 39.5 MB(MESS 343 · LAYOUT 8 · MENULIST 22 ·
TEXT 6), `code.ips` 70바이트, 타이틀 ID `0004000000065E00`. 2GB 대신 40MB다.
`--verify-rom` 으로 **379개 전부가 재빌드된 ROM 안의 같은 경로와 바이트 단위로
동일**함을 확인했다(0 differ, 0 missing). 팩은 게임 데이터를 포함하므로 배포하지
않는다 — 각자 자기 ROM에서 만든다(브라우저 도구에도 같은 모드가 있다).

`code.ips`는 압축을 푼 실행 코드에 대한 패치다(Luma가 그 시점에 적용한다).
생성한 IPS를 원본에 적용해 검토된 패치 바이트와 같은지 확인한 뒤에야 파일로 쓴다.
IPS 오프셋은 3바이트라 16MB를 넘는 코드는 거부한다 — 조용히 잘라내면 부팅은 되고
동작이 이상한 콘솔이 나온다.

### 브라우저에서 적용하기

아무것도 설치하지 않고 ROM을 끌어다 놓는 쪽이 필요하면 `web/apply`가 그것이다.
페이지는 **같은 파이프라인을 그대로** wasm(Pyodide)에서 돌린다. 자바스크립트로 다시
구현하지 않는 이유는 분명하다 — 검증된 파이프라인의 사본이 하나 더 생기면 두 사본은
반드시 갈라지고, 갈라진 쪽이 조용히 틀린다. 여기서는 결과 해시가 제작자 빌드와 같은지로
매번 확인한다.

```bash
python3 tools/deploy_web.py --root /srv/krpatch-web --fetch-pyodide
python3 web/serve.py --port 8123          # 개발용, 배포와 같은 COOP/COEP 헤더
node web/run_headless.mjs "http://127.0.0.1:8123/selftest/engine.html?rom=…&bundle=…&keys=…"
```

실측(헤드리스 크로미움 147, i5-9500):

| 대상 | 명령줄 | 브라우저 | 결과 |
|---|---|---|---|
| 레퍼런스 타이틀 249 MB CIA | 9.7초 | 66–80초 | 해시 동일 |
| DQ7 2.0 GB 3DS | 2분 14초 | 8분 6초 | 해시 동일 |

실기용 팩도 브라우저에서 만든다(같은 페이지의 "실기용 Luma3DS LayeredFS 팩").
컨테이너를 다시 만들지 않으므로 재빌드보다 빠르고 임시 공간도 적게 쓴다.

업로드는 없다. 파일은 워커로만 전달되고, 임시 파일은 브라우저의 OPFS(디스크)에
쓰인다 — DQ7 한 번에 6.3 GB. 브라우저에서 이걸 성립시키는 데 세 가지가 필요했다.

- **OPFS를 Emscripten 파일시스템으로 잇는 다리**(`web/apply/opfs-bridge.js`).
  Pyodide의 `mountNativeFS`는 디렉터리 전체를 램에 복사해 두고 나중에 되쓴다. 스크래치가
  4.3 GB인 작업에는 쓸 수 없다. OPFS 동기 접근 핸들은 디스크에 스트리밍하지만 만드는
  일이 비동기이고 파이썬의 `open()`은 동기다. 그래서 프록시 워커가 실제 파일을 만지고,
  파이오다이드 워커는 `SharedArrayBuffer` + `Atomics.wait`로 그것을 동기적으로 기다린다.
  이 때문에 cross-origin isolation(COOP/COEP)이 필요하다.
- **병합 창.** 파이썬은 8 KB 단위로 읽고 쓴다. 왕복 하나가 19 µs라 그대로 흘리면 1.5 GB
  재조립이 10분을 넘긴다. 열린 파일마다 4 MB 창을 두어 순차 접근을 뭉치고, 크기는
  노드에 기억해 `stat` 왕복을 없앤다. 실측으로 읽기 증폭 6.2 GB → 0.4 GB.
- **메모리 심볼릭 링크 표.** OPFS에는 링크가 없다. 그런데 어댑터는 손대지 않는 RomFS를
  링크로 세운다(DQ7은 1.4 GB 중 두 디렉터리만 실제로 복사한다). 링크를 지원하지 않으면
  매번 기가바이트를 옮겨야 한다.

크롬·엣지 최신 버전이 필요하다(OPFS 동기 접근 핸들, `SharedArrayBuffer`). 서버는 정적
파일만 주면 되고, 그 경로에 COOP/COEP 헤더가 붙어 있어야 한다.
## 법적 사항

**무엇이 합법인지는 당신이 판단한다. 이 프로젝트가 대신 판단해주지 않는다.**

이 저장소는 소스만 배포한다 — 게임 데이터, ROM, 추출/번역된 텍스트, 키 소재, 폰트 모두
포함하지 않는다. 패치할 게임, 덤프에 필요한 키 소재, 임베드할 폰트는 당신이 준비하며 그 셋과
당신이 배포하는 결과물 전부에 대한 책임도 당신에게 있다. 저작권과 기술적 보호조치 우회 관련
법률은 국가마다 다르므로 본인 관할 법을 확인하라.

여기 있는 어떤 기능도 합법성에 대한 추측을 근거로 빠지지 않았다. 전문은
[NOTICE.md](NOTICE.md)를 보고, 보증 부인은 MIT 라이선스를 보라 — 전면 적용된다.

레퍼런스 빌드는 [NeoDunggeunmo](https://github.com/Dalgona/neodgm)(OFL-1.1)를 사용하며 이를
명시한다.

## 라이선스

MIT — [LICENSE](LICENSE) 참고.
