---
type: plan
task_slug: coverage-bias-audit
status: in-progress
created: 2026-12-06
tags: [embedeval, plan, methodology, coverage, bias, verification]
---

# PLAN: 커버리지·편향 감사(2026-12) 대응 — 채점 신뢰성 먼저, 커버리지는 그 다음

**Task:** 2026-12 커버리지·편향 감사가 지적한 문제를, 재실행 비용이 작고 점수 해석을
가장 크게 바꾸는 것부터 순서대로 고친다.
**Created:** 2026-12-06

## Executive summary

**TL;DR:** 헤드라인 pass@1은 검증 수준이 다른 다섯 가지 slice를 한 숫자로 섞고, 검증하지
않은 단계는 통과로 센다. 그래서 (1) 검증 레벨별로 쪼개 보고하고, (2) 싸게 올릴 수 있는
케이스를 실행 검증으로 올리고, (3) L2를 문구 매칭에서 숨겨진 assert로 바꾸고,
(4) 비-Claude 대조군으로 자기선호·하네스 효과를 분리한 **다음에** 커버리지를 넓힌다.

### 감사의 핵심 사실 (267 케이스, main b67d20d 기준)

| 검증 레벨 | 실제 하는 일 | 케이스 |
|---|---|---|
| A. 정적만 | 빌드 파일 없음 또는 비-Zephyr SDK → L1/L2 자동 통과, L0/L3 regex만 | 104 |
| B. l1_skip | 참조가 안 빌드돼 L1/L2 자동 통과 | 78 |
| C. 컴파일만 | nrf52840dk 등 하드웨어 보드 또는 l2_skip | 20 |
| D. 실행 | native_sim 실행, 종료 코드만 | 18 |
| E. 실행+출력 | native_sim 실행 + stdout 키워드 | 47 |

- 68%(A+B)가 컴파일·실행 없이 regex로만 채점된다. 같은 모델(Opus 5)이 정적 slice에서
  77–91%, E slice에서 36%를 받는다 — 카테고리 순위는 역량보다 검증 레벨을 반영한다.
- skip = pass: 미검증과 통과가 구분되지 않는다.
- 결과 4개가 모두 Claude, 케이스 작성도 Claude와 함께 했다 — 대조군이 없다.
- 커버리지: Zephyr 72%, 100% 단일 파일 C 신규 생성, CAN·Modbus·USB·DSP·MISRA·디버깅·
  테스트 작성·레지스터 레벨 0–3건.

### 이 계획이 감사 권고와 다른 점

- **skip/pass 분리를 1순위로.** 검증 레벨은 결과가 아니라 케이스 메타데이터의 성질이라,
  기존 tracker만으로 모든 모델에 소급 적용된다(재실행 0). 이후 단계의 효과를 재는
  기준선도 된다.
- **L2는 단기안(프롬프트에 출력 문자열 명시)을 건너뛰고 숨겨진 Ztest 하네스로 직행.**
  단기안도 프롬프트 해시를 바꿔 전 모델 재실행이 필요하고, 모델이 문구를 맞추는 게임이
  남는다. 어차피 재실행할 거면 오탐·미탐을 한 번에 없애는 쪽으로.
- **비-Claude 대조군을 P0 끝에서 2단계 직후로 당김.** 인프라가 거의 필요 없고(litellm),
  1–3단계를 아무리 해도 자기선호·하네스 문제는 풀리지 않는다.
- **플랫폼 목표 분포는 설문 점유율이 아니라 "실행 검증 가능한 플랫폼마다 최소 N건".**
  실행 인프라 없는 플랫폼에 케이스를 늘리면 정적 slice만 커진다.
- **저자 편향 대응을 대조군 하나에 맡기지 않음.** 체크 수정의 근거를 대조군 모델의 정답
  변형까지 넓히고, 케이스 표본(20건)을 사람 전문가가 리뷰한다.

## 단계

### 0단계 — 2026-12 체크 수정과 Sonnet 5.5 재채점 (완료)

결과와 근거는 [`docs/CHECK-QUALITY-AUDIT-2026-12.md`](../docs/CHECK-QUALITY-AUDIT-2026-12.md).
L2 문구 수정으로 L3까지 처음 도달한 10건도 전부 체크 결함이어서 2차로 고쳤다(9케이스).

이미 한 것: L2 `expected_output.txt`를 프롬프트가 인용한 문자열 ∩ 참조가 실제 출력하는
문자열로 재생성(37 재작성, 65 삭제), L3 체크 6개 수정 + negatives, Dockerfile의
`|| true` 마스킹 제거, Sonnet 5.5 n=3 재채점.

**알려진 부작용:** 키워드가 빠진 65 케이스는 E→D(실행만)로 내려가 미탐이 늘었다.
security-001은 `psa_import_key failed`를 출력해도 L2를 통과한다. 3단계가 메운다.

### 1단계 — skip과 pass 분리, 검증 레벨별 보고 (재실행 0)

**What**
- `src/embedeval/verification.py`: 케이스 디렉터리 → `VerificationLevel`
  (`static`, `l1_skipped`, `compile_only`, `executed`, `executed_output`).
  evaluator와 같은 판정 함수(`_is_esp_idf_case`, `_is_stm32_case`, `_is_l1_skipped`,
  `_is_l2_skipped`, `_get_build_board`, `_is_native_sim_board`)를 재사용해 판정이
  evaluator와 어긋나지 않게 한다.
- 스코어러: 모델별 레벨별 (passed, total, pass@1) 집계. "실행 검증 slice"(D+E)와
  "정적 slice"(A+B) pass@1을 함께 보고.
- 리더보드: 레벨별 pass@1 표 + 모델 비교 표에 실행 검증 slice 칼럼, 체크 기준 버전
  칼럼(2026-12 / 2026-09 / 그 이전).
- `embedeval list`/`categories`에 레벨 분포 표시(케이스 작성 시 즉시 보이게).

**Acceptance**
- 레벨 분포가 감사 표와 일치(0단계로 E→D 이동분 반영해 재계산).
- tracker 기반으로 5개 모델 전부 레벨별 pass@1이 나온다(재실행 없이).
- 테스트: 레벨별 판정 각 1건 이상 + 경계(ESP/STM32, l1_skip+l2_skip 동시, 메타데이터
  누락).

### 2단계 — 싸게 실행 검증으로 올리기

**재확인(2026-12-06):** 앞서 "l1_skip 88건 중 36건은 참조가 이미 빌드된다"고 했던 것은
틀렸다. 그 36건 중 10건(linux-userspace 4, ota-rauc/swupdate 6)은 빌드 파일이 아예 없어
빌드 대상이 아니었다. 실제로 참조가 빌드되는 건 **26건**이고, 그중 23건은 nrf52840dk +
`l2_skip`이라 해제해도 **C(컴파일만)** 로 올라갈 뿐 실행되지 않는다. native_sim은 3건뿐
(그중 2건도 `l2_skip`).

그래서 2단계는 두 갈래다.

**2a. l1_skip 해제 (B→C, 26건)**
- 참조가 빌드되는 26건의 `l1_skip` 제거 → 참조 L0–L3 통과 확인 → 레벨 재계산.
- 효과: 컴파일 오류·이름 충돌(예: watchdog-010에서 Sonnet 5.5가 정의한 `wdt_setup()`이
  Zephyr syscall과 충돌)이 잡힌다. 실행 검증 slice는 거의 늘지 않는다.
- 빌드 파일 없는 10건은 `l1_skip`이 의미 없으므로 플래그를 지운다(레벨은 이미 A).
- 같은 정리: nrf52840dk + `l2_skip` 케이스에 남은 `expected_output.txt`(실행되지 않으므로
  죽은 파일) 삭제.

**2b. native_sim으로 옮겨 실행 (C→D/E)**
- 실행 slice를 실제로 키우는 건 이쪽이다. nrf 전용 주변장치를 native_sim의 에뮬레이터
  (`zephyr,gpio-emul`, `zephyr,i2c-emul`/`spi-emul` + 센서 emul, `zephyr,counter-...`,
  `zephyr,adc-emul`, wdt는 `zephyr,native-sim` counter 기반 등)와 DT overlay로 대체할 수
  있는 케이스부터 옮긴다.
- 참조가 안 빌드되는 52건(nrf DT alias 부재 등)도 이쪽으로 같이 처리하거나, 못 고치면
  헤드라인에서 제외. private 빌드 불가 12건도 같은 처리.

**Acceptance:** 해제·이동한 케이스마다 참조 통과. 재채점은 Sonnet 5.5만(디테일 보유).

**결과 (2026-12-07)**

- 2a: `l1_skip` 36건 제거. `nrf52840dk + l2_skip` 케이스의 `expected_output.txt`는 지우지
  않았다 — 프롬프트가 인용하는 문자열만 남은 출력 계약이라, 케이스를 실행 가능한 보드로
  옮기면 그대로 쓰인다.
- 2b 평가기: L2가 `qemu_*` 보드도 실행한다(이미지의 Zephyr SDK에 QEMU가 이미 있다). 출력에
  `>>> ZEPHYR FATAL ERROR`가 있으면 L2 실패 — QEMU에서는 fatal error 뒤 CPU가 멈춘 채
  타임아웃(137)까지 가고, 비필수 스레드의 폴트는 그 스레드만 죽이므로 종료 코드로는 못 잡는다.
- 2b 케이스: 참조 API 드리프트 7건, 모든 제출이 링크에 실패하던 prj.conf 누락 약 20건,
  native_sim 에뮬레이터(ADC, DMA, counter, UART, BMI160, GPIO LED·버튼) 이전, QEMU 이전
  2건(thread analyzer → qemu_cortex_m3, userspace 메모리 도메인 → qemu_x86), PSA PS를
  Zephyr secure storage로(security-005). networking-007은 프롬프트·체크가 존재하지 않는
  `dns_get_default_context()`를 요구하고 있어 프롬프트도 고쳤다.
- **실행 레벨로 올리는 기준:** 참조의 주 경로가 에뮬레이션 환경에서 실제로 실행될 때만 D/E.
  에뮬레이터 때문에 곧장 에러 경로로 빠지면(BT 컨트롤러 없음, 네트워크 인터페이스 없음,
  SPI 대상 없음, counter 워치독이 `WDT_OPT_PAUSE_HALTED_BY_DBG` 거부) 컴파일만(C).
- **보드를 바꾸면 프롬프트가 바뀐다** (`Target board:` 줄). 보드를 옮긴 19건과
  networking-007은 저장된 생성물을 재채점하지 않고 Sonnet 5.5로 3회 다시 생성했다.
- 실행 레벨 참조 전부를 L2까지 다시 돌렸다(`verify_results.py`는 L0/L3만 본다). dma-002
  참조가 native_sim에서 세그폴트 — 프롬프트가 고정 물리 주소(0x40012400)에서 읽으라고 하므로
  어떤 정답도 통과할 수 없었다. `l2_skip`(C)으로 내렸다.
- 레벨 변화(public 219): B(l1_skip) 78 → 14 (플래그 기준 88 → 14), 컴파일만(C) 9 → 50,
  실행(D+E) 48 → 71. 정적(A) 84는 그대로 — 2c 대상.
- 2b 재채점에서 처음 컴파일·실행된 결과를 케이스별로 확인했더니 결함이 둘 더 나왔다.
  - security-007: 프롬프트가 Zephyr에 없는 `tls_sec_tag_t`를 지시(실제 타입은
    `sec_tag_t`). 이전엔 `l1_skip`이라 안 드러났고, 3회 모두 프롬프트를 따라 컴파일 실패.
    프롬프트를 고치고 3회 다시 생성.
  - dma-011: L0 체크가 이름 붙은 descriptor 3개와 리터럴 `3`만 인정해서, 배열 + 루프로
    연결하고 `NUM_BLOCKS`로 센 정상 코드를 떨어뜨렸다. 배열·매크로를 인정하도록 고치고
    negatives 4개 추가.
  - 나머지 새 실패는 실제 결함: adc-001 `k_sleep(int)`(3회), storage-003/007 변수명
    `lfs_mount`가 littlefs의 `lfs_mount()`와 충돌, storage-012 Kconfig 없이
    `sys_rand32_get()` 사용(링크 실패), networking-008 n3 MQTT 5 시그니처
    `mqtt_disconnect` 인자 2개.
- 2b 재채점(2026-12-07, 위 두 수정 포함): 78.7 / 77.2 / 78.7%, 평균 **78.2%** (n=3, 626/801,
  95% CI 75.2–80.9%). 2a 대비 바뀐 결과 15건(3회 합): 통과→실패 9건은 위 실제 결함,
  실패→통과 6건은 dma-002(참조가 세그폴트 나던 케이스를 컴파일 전용으로), dma-011,
  networking-007(프롬프트 수정 후 재생성). `verify_results.py` 3회 모두 오판정 없음.
  레벨별: 정적(A+B) 84.5%, 컴파일만 72.1%, 실행(D+E) 73.9%.

**남은 `l1_skip` 14건 — 케이스 재설계가 필요한 것들**

| 케이스 | 이유 |
|---|---|
| ota-003/005/006/007 | `zephyr/dfu/dfu_target.h`는 nRF Connect SDK 전용, 업스트림 Zephyr에 없음 |
| sensor-driver-007 | 프롬프트가 존재하지 않는 `SENSOR_ATTR_FIFO_WATERMARK`를 지시 |
| sensor-driver-005/006 | 커스텀 드라이버인데 `DT_DRV_COMPAT`·바인딩이 없음 (케이스에 `dts/bindings` 필요) |
| sensor-driver-002 | 온도 data-ready 트리거 — 트리거를 지원하는 온도 센서 에뮬레이터 없음 |
| power-mgmt-004/005 | PM 액션 콜백을 정의만 하고 어떤 장치에도 붙이지 않음 (프롬프트 설계 결함) |
| power-mgmt-008 | `pm_state_force` — nRF52840에 `HAS_PM` 없음 |
| memory-opt-006 | 출력이 Kconfig 줄과 C 코드를 한 파일에 섞는 형식이라 그대로는 빌드할 수 없음 (출력 형식 재설계 필요; 002/008은 2c에서 `kconfig_check`로 전환) |

**2c. Kconfig 조각을 실제 Kconfig로 판정 (A→C, 완료)**

- 평가기: `kconfig_check` 메타데이터가 있는 케이스는 L1에서 빈 앱을 모델 출력 `prj.conf`로
  configure하고(`west build --cmake-only`, `mcuboot: true`면 MCUboot도 함께), Kconfig 경고를
  파싱해 판정한다(`src/embedeval/kconfig_check.py`). 실패 조건은 다섯 가지다.
  - 어느 트리에도 없는 심볼
  - 프롬프트 없는(사용자가 설정할 수 없는) 심볼
  - choice에서 진 값
  - 형식이 깨진 줄
  - 의존성 미충족으로 값이 안 먹은 대입. 단 보드·DT가 채워야 하는 의존성(`DT_HAS_*`,
    `HAS_*`, `SOC_*`…)은 면제한다.
- 참조 21건 중 12건이 틀려 있었다. 없는 심볼(`SPI_DMA`, `BT_COEX`, `IMGMGR_VERBOSE_ERR`,
  `BOOT_IMAGE_NUMBER`), nRF Connect SDK 전용 심볼, 숨은 심볼(`BOOT_ENCRYPT_RSA`), 조용히
  무시되던 대입이 섞여 있었고, 모든 모델이 같은 실수를 반복해 kconfig·boot가 4모델 모두
  ~100%였다.
- 케이스: public 18건 + private 4건에 `kconfig_check`. 참조만 고친 4건, 프롬프트까지 고친
  6건(재생성). private boot-009·kconfig-010은 NCS 전용이라 `l1_skip`(재설계 대상).
- 2c 재채점(2026-12-07, 프롬프트가 그대로인 저장 생성물): 76.4 / 75.3 / 76.4%, 평균 **76.0%**
  (n=3, 609/801, 95% CI 73.0–78.9%). 2b 대비 21건(3회 합) 변화: 통과→실패 19건은 모두 실제
  조각 결함(`BT_MESH_PROV` 프롬프트 없음, `MINIMAL_LIBC_MALLOC_ARENA_SIZE` 없음,
  `_AUTO`가 켜진 채 `BOOT_MAX_IMG_SECTORS`, `STACK_CANARIES` choice 패배, 숨은
  `BOOT_ENCRYPT_RSA` 대입 등), 실패→통과 2건은 kconfig-001 참조·체크 수정.
  `verify_results.py` 3회 모두 오판정 없음. 프롬프트를 고친 6건은 2d 재생성분으로 판정.

**2d. DT overlay를 실제 보드 devicetree로 판정 (A→C, 완료)**

- 평가기: `devicetree_check: {board}` 케이스는 L1에서 빈 앱에 모델 출력을 `app.overlay`로
  넣고 그 보드로 configure한다. `devicetree error`(문법, 없는 라벨·phandle, 중복 라벨,
  바인딩 위반)가 나오거나 devicetree가 생성되지 않으면 실패한다
  (`src/embedeval/devicetree_check.py`). 핀·DMA 요청 번호·클럭이 실제 하드웨어와 맞는지는
  L3 체크가 본다.
- 참조 10건 중 7건을 Zephyr가 거부했다.
  - BME280에 `int-gpios` (BME280에는 인터럽트 핀이 없다)
  - SoC 내장 플래시와 겹치는 `flash0` 라벨 (2건)
  - 보드에 sleep 상태가 이미 있는데 `pinctrl-names = "default"`만
  - 바인딩이 허용하지 않는 CAN 트랜시버 자식 노드
  - 어느 한 보드에도 같이 없는 라벨 조합(`can0`, `dma0`, `uart0` + `&rcc`)
  - 추가로 002는 `jedec,spi-nor`의 `size`를 바이트로 줬다(바인딩은 비트).
- 케이스: overlay는 보드마다 다르므로 각 케이스가 보드를 정했다. 001·002·003·005·006·009·010은
  nRF52840 DK, 004·007·008은 NUCLEO-G474RE. 7건은 프롬프트·참조·체크를 다시 썼고
  (BMP388 + 인터럽트, spi1 NOR 크기 비트 단위, `zephyr,user` GPIO, uart0 핀 이동 + sleep
  상태, FDCAN1 + MCP2562FD `phys`, USART1 HSI16 커널 클럭, USART1 DMAMUX 요청 24/25),
  003·009·010은 보드만 붙였다. 다시 쓴 체크마다 결함을 심은 negatives를 붙였다.
- `check_utils`에 overlay 헬퍼를 추가했다(`dt_node_bodies`, `dt_iter_nodes`,
  `dt_property_cells`, `dt_int`, `dt_node_status_okay`).

**프롬프트의 보드 줄 (2d에서 발견).** `runner._inject_board_target`이 `build_board`가 없는
모든 케이스에 `Target board: native_sim`을 붙이고 있었다. 리눅스·ESP-IDF·STM32 HAL·FreeRTOS
75건과 STM32·nRF 보드로 판정하는 Kconfig·DT 조각 전부에 해당했다. 이제는 다음처럼 정한다.
- Zephyr 케이스: `build_board`, 없으면 조각 체크의 보드, 그것도 없으면 `native_sim`
- 그 외 SDK: 보드 줄을 붙이지 않는다

이 때문에 프롬프트가 바뀐 106건(private 포함)은 Sonnet 5.5로 3회씩 다시 생성했다.

**2d 재채점 (2026-12-07):** 76.4 / 73.8 / 74.9%, 평균 **75.0%** [71.9, 77.9]. 2c 대비 바뀐
결과 57건(3회 합계)은 대부분 다시 생성한 106건의 표본 차이다. 세 번 모두 같은 쪽으로 바뀐 케이스는
하나씩 읽었다.
- device-tree-007: overlay 게이트가 세 번 모두 거부. G4에 없는 `STM32_SRC_HSI16`,
  `STM32_CLOCK_BUS_APB2`를 썼다. 진짜 오류.
- yocto-007: 이미지 레시피에서 `IMAGE_ROOTFS_SIZE =`(poky 관례는 `?=`). 체크 유지.
- 체크 결함 5개(정상 코드를 떨어뜨림), 고침:
  - SWUpdate libconfig 헬퍼가 `=`만 받았다. libconfig는 `:`도 같은 뜻이다
    (ota-swupdate-001..004)
  - linux-driver-010: `module_platform_driver()`만 받음 → `platform_driver_register()` +
    `module_init()`도 인정. 또 프로세스 문맥의 기기 목록용 mutex까지 "IRQ 공유 상태에 mutex"로
    떨어뜨렸다 → IRQ 핸들러 안의 mutex만 본다
  - linux-driver-017(비공개): `GPIOD_OUT_LOW`로 얻을 때 방향이 정해지는 것을 인정,
    `return dev_err_probe(dev, PTR_ERR(...))` 인정
  - stm32-lowpower-001(비공개): Stop 진입이 `main()` 아래 헬퍼에 있으면 텍스트 위치 비교가
    뒤집혔다 → `ordered_in_call_flow`
  완화마다 결함을 심은 negatives를 붙였다. 같은 생성물로 다시 판정하면 17건이 통과로 바뀌어
  77.2%가 된다. 수치는 다음 전체 재채점(3단계 병합 후)에 반영한다.

### 3단계 — L2를 숨겨진 Ztest 하네스로

**What**
- 대상: 0단계에서 출력 검사가 빠진 65건 + E 레벨 37건부터.
- 프롬프트를 "이 시그니처의 함수/모듈을 구현"으로 바꾸고, 케이스에 숨겨진 `tests/`
  (Ztest)를 둬 L2가 assert 결과로 판정. stdout 문구 매칭 제거.
- 실패 메시지 부재 검사 등 임시 보강은 하지 않는다(문구 게임이 남음).

**Acceptance:** 케이스마다 참조 통과 + negatives 변이가 assert에서 실패. 프롬프트가
바뀐 케이스는 기존 모델 결과와 비교 불가로 표시.

**설계 (2026-12-07 확정, 시범 5건으로 검증)**
- 케이스에 `checks/ztest/*.c`가 있으면 L1이 그 묶음을 모델 코드와 같은 펌웨어에 링크하고,
  L2는 Ztest 요약으로 판정한다(`src/embedeval/ztest_harness.py`). 새 검증 레벨 F
  (`executed_tests`).
- Ztest가 `main`을 제공하므로 빌드할 때만 모델의 `main()`을 `embedeval_app_main()`으로
  바꾼다(`-Dmain=embedeval_app_main`, `src/main.c`에만). 정적 스레드는 그대로 뜨고,
  `main()`의 설정이 필요한 테스트는 `embedeval_start_app_main()`으로 스레드에서 돌린다.
- 프롬프트가 인터페이스를 이름으로 밝힌다. 세 가지 형태:
  - 정확한 시그니처의 함수(`nvs_store_put`, `rb_put`, `aes256_cbc_encrypt`)
  - 테스트가 읽는 전역(`counter`)
  - 모델 코드가 호출해야 하는 훅(`consume_value()`; 정의는 테스트 쪽)
  Zephyr API 이름을 새로 알려주지는 않는다(암묵 프롬프트 원칙 유지).
- L2 통과 조건: 모든 숨은 suite가 PASS 요약을 낸다. 요약 전에 타임아웃(10초)이나
  `ZEPHYR FATAL ERROR`면 실패. 인터페이스가 없거나 시그니처가 다르면 L1(빌드) 실패.
- 각 케이스는 `checks/ztest_negatives.py`(결함 심은 참조 변이 3개 이상)를 갖고,
  `scripts/verify_hidden_tests.py`(Docker)가 참조 통과 + 변이 전부 L1/L2 실패를 증명한다.
  `tests/test_hidden_test_cases.py`는 빌드 없이: 테스트가 링크하는 심볼이 전부 프롬프트에
  나오는지, 변이가 참조를 실제로 바꾸는지, `expected_output.txt`가 같이 있지 않은지.
- 숨은 테스트가 다루는 동작을 텍스트 위치로 흉내 내던 L3 체크(마운트→쓰기 순서,
  init→import 순서, "head/tail이 있으면 FIFO")는 지우거나 `ordered_in_call_flow`로 바꾼다.

**시범 결과 (5건, 결함 25개 전부 검출)**
- storage-001 NVS: 덮어쓰기, id 독립, 32비트 전체, 없는 id → `-ENOENT`, 재마운트 후 유지
- isr-concurrency-001 링버퍼: FIFO, full 보고·덮어쓰기 없음, wraparound, k_timer ISR
  생산자 + 스레드 소비자 400바이트 무손실. 프롬프트의 "header and source"(단일 파일
  채점과 모순)도 고침
- timer-001: 250/1250/2750 ms 시점 카운트 0/2/5
- threading-001: `consume_value()` 훅으로 ~1초간 0부터 빈틈·중복 없이 도착
- security-001: NIST SP 800-38A F.2.5 벡터 복호, 테스트 자체 키로 모델 암호문 복호,
  호출마다 새 IV, 부분 블록 거부, 성공·오류 경로 키 슬롯 누수(40회 반복)
- **발견:** security-001 참조는 처음부터 런타임에 실패하고 있었다. prj.conf에
  `PSA_WANT_KEY_TYPE_AES`/`PSA_WANT_ALG_CBC_NO_PADDING`이 없어 `psa_import_key()`가
  `PSA_ERROR_NOT_SUPPORTED`(-134)를 냈는데, D 레벨 L2는 "죽지 않았다"만 봐서 통과했다.
  실행 레벨 참조 전부를 출력과 함께 다시 돌려 같은 문제를 찾는 중.

**확대 (2026-12-07, 공개 E 레벨)** — 시범 5건 + 24건 = 29건 F 레벨. 모두 참조 통과 +
결함 변이 전부 L2에서 검출(`verify_hidden_tests.py`는 이제 빌드조차 안 되는 변이도 문제로 센다).
- threading-002/003/004/005/008, timer-002/003/004: 훅(`event_received`, `work_tick`,
  `alarm_fired` …)이 호출 시각·문맥(ISR/워크큐/스레드)·우선순위를 기록하고 테스트가 판정.
- security-002..008: 알려진 답 벡터(FIPS 180-2, RFC 5869 A.1, RFC 4231 1·2, NIST
  SP 800-38A)와 PSA에서 다시 읽은 상태(키 정책, protected storage, TLS 자격증명)로 판정.
  security-002는 프로그램 자신의 `expected_hash` 상수를 테스트가 다시 계산해 비교한다(지어낸
  다이제스트를 잡는다).
- dma-005/006/008/011/012: 테스트가 자기 버퍼로 `dma_copy()`를 길이별·연속 5회 호출하고
  독립 패턴과 비교(역방향 복사는 memcmp만으로는 통과했다).
- storage-007/008, sensor-driver-003/004: LittleFS 복구·기존 데이터 보존, NVS 스테이징
  이력(`nvs_read_hist`)과 남은 temp 폐기, BMI160 에뮬레이터에 값을 넣고 축별로 읽기, 속성
  읽어오기.
- E 레벨에 남긴 케이스: timer-008, isr-concurrency-007(native_sim엔 IRQ 우선순위가 없어
  검사할 동작이 없다), memory-opt-004(thread analyzer 출력 자체가 과제).

**확대 2 (2026-12-07, D 레벨 공개 12 + 비공개 4)** — F 레벨 공개 41건, 비공개 4건.
- 하네스에 `embedeval_run_app_main()`/`EMBEDEVAL_RUN_MAIN_EXPECT_OK()` 추가: 일을 하고
  return하는 프로그램은 `main()`을 끝까지 돌린 뒤 반환값과 남긴 상태(settings, LittleFS 파일,
  플래시 섹터, NVS)를 테스트가 직접 읽는다. 인터페이스가 `main()`뿐이라 **프롬프트가 안 바뀌고
  저장된 답을 그대로 재채점할 수 있다**: storage-002/003/004/005, gpio-basic-001/005/006
  (GPIO 에뮬레이터로 버튼 입력·채터링을 넣고 LED 출력을 샘플링), 비공개 timer-009(2초 이벤트에
  맞춰 반환), threading-009(워크 5개 완료 전엔 반환 불가).
- 인터페이스 한 줄 추가(프롬프트 변경 → 재생성): isr-concurrency-008(`spsc_q`, ISR 생산자),
  timer-005(전역 카운터 vs 경과 시간), adc-001(`latest_mv`가 에뮬레이터 입력을 따라감),
  memory-opt-007(`pool_init/alloc/free`, 외부 포인터 거부), memory-opt-012
  (`crc16_ccitt_calc`, 카탈로그 check 값 0x29B1 + 독립 구현 대조, 255바이트 초과 길이),
  비공개 threading-010(`rw_*`: 읽기 공유, 쓰기 배타, 1초 스트레스), security-010
  (`generate_signing_key`: 키 정책, 내보낸 공개키로 서명 검증, 작은 버퍼 오류).
- 저장된 Sonnet 5.5 답(프롬프트 불변 9건 × 3)으로 오탐 확인: 올바른 코드는 전부 통과.
  storage-003은 끝에 언마운트하는 정답이 있어 테스트가 `/lfs`를 다시 마운트하게 고쳤다.
- D 레벨에 남긴 케이스와 이유
  - uart-001: 프롬프트가 sleep 없는 폴링 루프를 요구한다. native_sim은 CPU가 쉬어야 시간이
    가므로 테스트 스레드가 영영 돌지 못한다. uart-002도 같은 보드 UART(pty)라 에뮬레이터 주입 불가.
  - dma-009(타임아웃·abort): 에뮬레이터 전송은 항상 끝나서 검사할 경로가 실행되지 않는다.
  - isr-concurrency-002..006/011, threading-006/011/012/013, memory-opt-001/003/011,
    timer-006, adc-002, sensor-driver-008, storage-012: 결과가 printk로만 드러나는 데모다.
    인터페이스를 붙이면 과제 자체가 바뀌어, 이번 범위에서 뺐다. threading-006(교착 회피)은
    단일 CPU에서 순서 역전을 강제할 방법이 없다.
  - memory-opt-005: qemu_x86 userspace라 별도 작업.
  - 비공개 isr-concurrency-009/010, memory-opt-009/010, security-009, storage-009/010,
    timer-010, ble-009/010, networking-009/010: 같은 이유(출력 전용, 컴파일 시점 검사, 에뮬레이터 한계).
- 고친 체크: 비공개 threading-010 `multiple_reader_threads`가 `writer_thread`를 reader로
  셌다("thread"에 "read"가 들어 있다). 루프 하나로 만든 reader 2개는 못 셌다. security-010
  순서 체크는 `ordered_in_call_flow`로. 둘 다 negatives에 결함 변이 추가.

**이 작업에서 나온 참조·프롬프트 결함** (기존 L2는 전부 통과시키고 있었다)
- dma-011·dma-012 참조는 데이터를 한 바이트도 옮기지 않았다. burst length 0이면 native_sim
  DMA 에뮬레이터가 아무것도 복사하지 않는데, 둘 다 성공 문구를 그대로 찍었다. 프롬프트에 1바이트
  data size·burst length를 명시. (앞서 "에뮬레이터가 multi-block을 못 한다"고 적은 것도 같은
  원인이었다.)
- storage-007: Zephyr LittleFS는 `FS_MOUNT_FLAG_NO_FORMAT`이 없으면 마운트 실패 시 스스로
  포맷한다. 참조의 복구 분기는 한 번도 실행되지 않았다. 프롬프트가 플래그를 요구하고 테스트가 확인.
- sensor-driver-004: 프롬프트가 full scale을 `{ .val1 = 4 }`로 지시했는데 Zephyr 단위는
  m/s²라 실제로는 ±2 g가 설정됐다. 또 `SENSOR_CHAN_ACCEL_XYZ`를 값 하나짜리 변수에 읽어
  스택을 덮어썼다. 둘 다 고침(`sensor_g_to_ms2()`, 3원소 배열).
- security-001(앞서): PSA_WANT 심볼 누락으로 처음부터 런타임 실패.
- dma-003/004/007: 에뮬레이터가 주 경로를 실행하지 못해(cyclic, 다중 채널) 컴파일 전용으로 내림.
- 비공개(스테이징만, 메인 재채점 끝난 뒤 적용): dma-010 컴파일 전용, security-010 prj.conf에
  ECC/ECDSA PSA_WANT 추가.

**3단계 재채점 (2026-12-07, Sonnet 5.5 n=3) — 75.0% → 79.4% [76.5, 82.1]** (n1 80.9 / n2 78.3 / n3 79.0)
- 입력: 2d 재채점 생성물에서 프롬프트가 바뀐 36건만 새로 생성한 답으로 바꿨다(공개 34, 비공개 2).
- 1차 재채점(76.9%)에서 결과가 바뀐 케이스를 전부 읽었다.
  - adc-001 프롬프트가 Zephyr에 없는 `K_MSLEEP`을 지시하고 있었다. 지시를 따른 답은 모든 실행에서
    컴파일에 실패했다. `K_MSEC`로 고치고 다시 생성했다. Zephyr 프롬프트가 언급하는 커널 심볼을 전부
    Zephyr 소스와 대조했는데, 없는 것은 이것 하나였다.
  - F 레벨 7건에서 정규식이 정답 20개를 떨어뜨렸다. 숨은 테스트는 전부 통과하는 답이다(L0에서 멈춘
    8개는 따로 L1/L2를 돌려 확인). 숨은 테스트가 대신하는 정규식은 지우거나 범위를 고쳤다
    (timer-005 `K_MSEC(100)` 리터럴, storage-008 파일 전체 순서 → `config_commit()` 안, memory-opt-007
    `return NULL`·포인터 비교 텍스트, dma-005 `flush_and_invd`, isr-concurrency-008
    `barrier_dmem_fence_full`, 비공개 threading-010 k_sem 관용구 6개, security-010 `#define` 비트 수).
- 최종 재채점은 1차와 비교해 정확히 이 20건만 바뀌었다(통과→실패 0). `verify_results.py`는 세 실행 모두 문제 없음.
- 검증 레벨별: 정규식 전용 82.4%(89건), 컴파일 전용 73.4%(94), 실행 82.9%(84). 실행 중 숨은 테스트(F) 95.6%
  (45건, 135회 중 129 통과), "죽지 않음"만 보는 D 65.7%(36건).
  - F의 실패 6건은 전부 실제 오류다: 프로그램 두 번 출력(timer-009 ×2), include 누락(dma-012),
    컴파일 오류(storage-003, storage-005), 메시지의 실제 SHA-256이 아닌 지어낸 해시(security-002).
  - F가 높은 이유 중 하나는 프롬프트가 함수 시그니처까지 정해 과제가 더 분명해졌기 때문이다. 쉬운 케이스를
    골라 옮긴 것은 아니지만, F와 D의 차이를 모델 역량 차이로 읽으면 안 된다.
- 공개 82.6%, 비공개 64.6%. 결과 `results/runs/*_n{1,2,3}-rescored-3b`,
  집계 `docs/BENCHMARK-n3-sonnet55-rescored.md`.

### 4단계 — 비-Claude 대조군

**What**
- litellm 직접 API로 최소 2계열(GPT, Gemini 또는 Qwen·DeepSeek) n=3.
- Claude도 raw API로 1회 → claude-code CLI 하네스 효과 분리.
- 체크 수정 근거를 대조군 정답 변형까지 확대. 케이스 20건 사람 리뷰.

**결정 (2026-12-07, 사용자):** 진행하지 않는다. 비-Claude 대조군 없이 Claude 모델만으로 간다.
자기선호·하네스 효과는 측정되지 않은 채 남으므로, 리더보드와 문서는 "Claude 모델 간 비교"로만
읽히게 쓴다.

### 5단계 이후 — 재보정과 커버리지

1. 난이도 재보정: Claude 모델들의 경험적 통과율로 easy/medium/hard 재지정. 전원 통과
   정적 케이스는 sanity로 내리거나 은퇴.
2. 비-Zephyr 실행 인프라 먼저: FreeRTOS(POSIX 포트 또는 QEMU mps2-an385), ESP-IDF(QEMU),
   STM32·베어메탈(arm-none-eabi + Renode), Linux 커널 모듈(kbuild + QEMU insmod).
3. 공백 도메인(각 8–10건): CAN/ISO-TP, Modbus RTU, USB device, 제어·DSP 폐루프,
   디버깅 진단, 테스트 작성, 레지스터 맵→드라이버, 실시간 타이밍.
4. 과대표 축소(Kconfig·DT·Yocto·boot, OTA)와 기본 주변장치 보강(UART·ADC·PWM 각 8+).
5. 과제 형식 다양화(수정·멀티파일·디버깅·포팅), 암묵 프롬프트 비중 확대.
6. P2: C++/Rust 소트랙, RISC-V·M33, ROM/RAM 실측, MISRA 보조 지표, HIL.

### 5단계 진행 기록

**5a. 전부 실패한 케이스 정리 (2026-12-07).** 재보정을 하려고 보니 3b 결과에서 Sonnet 5.5가
3회 모두 실패한 케이스가 37건이었다. 라벨을 "hard"로 바꾸기 전에 전부 원인을 확인했다.
- 12건(전부 비공개)은 레퍼런스부터 빌드되지 않았다. 아무 모델도 통과할 수 없는 케이스다.
  - 프롬프트가 Zephyr에 없는 API를 지시: storage-009 `flash_area_get_size`, ota-010 `dfu_target`
    (nRF Connect SDK 전용)
  - PM이 없는 nRF52에서 `pm_state_force`: gpio-basic-010, power-mgmt-009 → nucleo_l476rg로 이동
  - DT alias 없음 4건, 레퍼런스 API 오류 3건, prj.conf 누락 5건
- 레퍼런스가 통과하는 25건 중 실제 모델 실패는 2건(kconfig-002, device-tree-007)이고 boot-004는
  의도된 Kconfig 함정으로 남겼다. 22건은 체크·설정 결함이었다(호출 흐름 대신 파일 위치 비교,
  고정 길이 창, `#define` 미해석, API 변형 미인정, 프롬프트에 없는 요구, UART/엔트로피 드라이버 없는
  prj.conf).
- memory-opt-006: 답이 Kconfig와 C를 두 블록으로 내면 추출기가 C 블록만 남겨 Kconfig가 채점되지
  않았다. 프롬프트를 한 블록으로 바꿨다.
- 결론: 0/3 케이스 37건 중 34건이 채점·케이스 결함이었다. 단일 모델 실패율로 라벨을 다시 매기면
  "hard" 라벨 대부분이 고장 난 케이스에 붙었을 것이다.
- 프롬프트가 바뀐 5건은 n=3 재생성, 전체 재채점(run-id `n*-rescored-5a`).

**5a 재채점 결과:** 79.4% → 90.4% [88.1, 92.2] (`n*-rescored-5a`). 바뀐 실행 98개 중 통과→실패는 0개였다.
L1이 풀리면서 처음 L3까지 간 비공개 3건(isr-concurrency-009, sensor-driver-009, spi-i2c-009)도 전부 체크
결함이었다. "첫 번째 실패가 두 번째를 가린다"는 교훈이 그대로 반복됐다.

**5b. 1/3·2/3 케이스 37건 (2026-12-07).** 실패한 실행을 모두 읽었다.
- 실제 모델 실패: boot-006, kconfig-005, kconfig-006, networking-006, storage-012 n1, watchdog-006.
  3단계에서 이미 확인한 dma-012, storage-003, storage-005, security-002, timer-009도 포함.
- 나머지 22건은 케이스 결함으로 고쳤다. 유형은 5a와 같다(파일 위치 비교, 고정 창, 변형 미인정, prj.conf).
- 새로 나온 유형: **SDK 버전.** 이미지는 Zephyr 4.1로 고정인데 프롬프트에 버전이 없어서, 모델이 4.2의
  두 인자 `mqtt_disconnect`를 썼다. L1 실패를 전부 분류해 보니 이 문제는 networking-001/008뿐이었다.
  두 프롬프트에 버전 줄을 넣고 networking-008의 will 필드 경로를 4.1 구조체에 맞췄다.
- 거꾸로 너무 느슨했던 체크도 나왔다. ota-006은 해시 확인 전에 플래시에 쓰는 답을 통과시켰고,
  esp-sleep-001은 파일 어딘가에 `, 0)`만 있으면 레벨 1도 통과시켰다. 둘 다 결함 변이로 막았다.
- 프롬프트가 바뀐 3건(boot-008, networking-001/008)은 n=3 재생성, 전체 재채점 `n*-rescored-5b`.

**5b·5c 재채점:** 5b 96.5% [95.0, 97.6], power-mgmt-009 체크(`k_msleep` 미인정) 수정 후 5c **96.9% [95.4, 97.9]**
(97.4 / 96.6 / 96.6, 안정성 95.1%). 바뀐 실행은 매번 고친 케이스뿐이고 통과→실패는 0개, `verify_results.py`는
세 실행 모두 문제 없음. 남은 실패 25회는 전부 실제 실패다. 비공개 레퍼런스 48개가 이제 모두 빌드된다
(비공개 97.9%, 공개 96.7%).

**재보정 결정 (사용자, 2026-12-08):** 작성자 난이도 라벨은 그대로 둔다. 96.9%인 한 모델로 라벨을 다시 매기면
거의 전부 easy가 되기 때문이다. 대신 케이스별 풀이율과 포화 여부를 따로 보고한다:
`scripts/solve_rates.py` → `docs/SOLVE-RATES.md`. 아직 변별력이 있는 케이스는 16건이다.
`difficulty.calibrate_difficulty()`는 작성 라벨을 받도록 고쳤다(전에는 모든 케이스를 medium으로 가정해
"mislabeled" 분석이 무의미했다).

**다음: 거짓 통과 감사 (사용자 결정, 2026-12-08).** 지금까지는 실패만 읽었다. 통과한 답과 레퍼런스에 현실적인
버그를 심어 채점이 잡는지 확인하고, 더 많은 케이스를 숨은 테스트로 옮긴다. 정규식 전용 89건이 100%라
이 구간은 변별력이 없다. 그 다음에 더 어려운 케이스(6단계 이후)로 간다.

**남은 메모:** nrf52840dk의 WDT 드라이버는 `window.min > 0`과 채널별 다른 타임아웃을 거부한다
(`wdt_nrfx.c`). watchdog-004/009는 컴파일 전용이라 점수에는 영향이 없지만 프롬프트가 이 보드에서
실행 불가능한 동작을 요구한다. 실행 가능한 보드로 옮길 때 같이 고친다.

### 5′단계 — 거짓 통과 감사 (완료, 2026-12-09)

**방법.** 267개 케이스의 프롬프트에서 명시 요구사항을 하나씩 뽑아, 그 요구사항만 어기는 현실적인 위반을
레퍼런스에 심었다(에이전트 9개, 위반 2,628개). 각 위반을 L0/L3 정규식 → Docker 빌드 → 런타임 → 숨은 테스트까지
전체 채점에 넣었다. 레퍼런스가 바뀌어 위반이 더 이상 재현되지 않는 62개는 제외(적용 2,566개).

**결과(강화 전).** 1,367개(53%)가 채점 전체를 통과했다. 통과한 Sonnet 5.5 답 776개를 블라인드 보정한 리뷰로
읽었더니 25개(3.2%)가 실제로 프롬프트를 어겼다(보정: 심은 버그 95% 검출, 깨끗한 답 60개 중 오탐 0).
레퍼런스·프롬프트 결함 46건과 리뷰에서 나온 13건을 고쳤고, 프롬프트가 바뀐 15건은 n=3 재생성했다.

**강화 결정 (사용자, 2026-12-08): 안전 규칙 먼저, 정규식보다 테스트.** 오류 처리·순서·동시성·보안·상태 머신 구멍만
막고 값·출력 문구 구멍은 둔다. 실행되는 케이스는 숨은 테스트, 아니면 정규식 + 실패하는 negative. 리뷰에서 깨끗했던
저장 답은 새 체크를 모두 통과해야 한다. 1차(에이전트 11개)에서 약 450개, 2차에서 남은 안전 구멍 56개 중 51개를 막았다.
남긴 4개는 프롬프트가 해당 반환값 확인을 요구하지 않거나(ble-010, timer-003, timer-007) 변이가 재현되지 않는 경우
(power-mgmt-006). 작업 중 체크 5개가 모델 코드에서 뽑은 식을 `eval`로 계산하던 것을 `check_utils.eval_int_expr`로 바꿨고,
한 에이전트가 답을 호스트 gcc로 실행하는 체크를 썼던 것도 걷어냈다(CLAUDE.md 2026-12-09).

**채점 민감도** ([docs/GRADER-SENSITIVITY.md](../docs/GRADER-SENSITIVITY.md)): 심은 위반 검출률 46.7% → 66.4%(1차) → **68.5%**(2차),
케이스별 중앙값 44% → 73%. 2차에서 다시 열린 구멍 0. 남은 809개: 값 437, 기타 271, 출력 97, 안전 4.
레벨별로 숨은 테스트 86%, 나머지 56–67%; 빌드 단계가 없는 ESP-IDF(43%)·STM32 HAL(49%)이 가장 약하다.
**주의:** 강화가 바로 이 위반들을 표적으로 했으므로, 처음 보는 버그 검출률로 읽으면 과대평가다. 편향 없는 수치는
따로 만든 hold-out 위반 세트가 필요하다.

**재채점.** rescored-6(1차 강화 + 결함 수정) 94.8%, 2차 강화 후 최종 `n*-rescored-7` **94.9% [93.1, 96.2]**
(95.9 / 94.0 / 94.8, 안정성 92.1%). 2차 강화로 바뀐 결과는 ota-009 n3(체크 오류 수정으로 실패→통과) 하나뿐이고,
`verify_results.py`는 세 실행 모두 문제 없음. 남은 실패 41회(25케이스): Kconfig가 조용히 버리는 설정과 없는 STM32 클럭
매크로(이전과 동일), 그리고 새 요구사항 체크가 잡은 실제 위반(ota-003/005, dma-010, storage-012, networking-009 등).
레벨별(n=3 합산): 정규식 전용 98.8%(85건), 컴파일 전용 91.4%(101건), 실행 95.1%(81건, 숨은 테스트 46건은 95.7%).
비공개 91.7%, 공개 95.6%.

**남은 메모:** 워치독·OTA 케이스에 400–490줄짜리 관계 분석 헬퍼가 케이스마다 복제돼 있다(`check_utils`로 올릴 후보).
비공개 negatives는 `tests/test_negatives.py`가 돌리지 않는다(stm32-freertos-002에는 옛 형식 `should_fail` 항목이 있다).

### 5″단계 — hold-out 위반 세트로 채점 민감도 재측정 (완료, 2026-12-10)

**방법.** 5′단계의 68.5%는 강화가 표적으로 삼은 위반으로 잰 값이라, 체크 파일과 1차 위반 세트를 보지 못한 에이전트 9개가
새 위반 3,335개를 썼다(요구사항마다 하나, 종류: safety/value/print/other). 같은 세트를 현재 채점기와 감사 전 채점기
(공개 `267b18b`, 비공개 `146ce4d`)에 모두 돌렸다. 채점을 통과한 위반은 프롬프트·레퍼런스·diff만 보는 블라인드 리뷰로
판정해, 실제로 프롬프트를 어기는 3,223개만 셌다.

**결과.** 현재 채점기 **57.8%** [56.1, 59.5], 감사 전 41.4%. 종류별: 안전 78.8%(전 42.5%), 값 48.7%, 기타 58.9%,
출력 8.6%. SDK별: embedded-linux 63.8, zephyr 58.1, freertos 54.5, stm32-hal 43.2, esp-idf 34.1. 같은 위반 3,215개를
짝지어 보면 새로 잡힌 525개, 새로 놓친 1개(ota-011). 5′의 68.5%는 약 11%p 낙관적이었지만 안전 규칙 강화는
처음 보는 버그에도 일반화됐다.

**결정 (사용자, 2026-12-10): 세트를 쓰지 않고 측정 기준으로 남긴다.** hold-out 위반으로 드러난 구멍은 막지 않는다.
나중에 채점기를 바꾼 뒤 같은 세트로 다시 잴 수 있게 하려는 것이다. 위반 내용은 비공개 케이스 코드를 담고 있어
저장소 밖(`embedeval-work/s7/`)에 둔다.

**결함 수정.** 작성 에이전트가 보고한 레퍼런스·프롬프트 결함 35건을 하나씩 검증해 34건을 확인(1건은 이미 수정,
9건 기각)하고 모두 고쳤다. 프롬프트가 바뀐 11건(networking-007, linux-userspace-003, power-mgmt-008/010, yocto-004,
ota-rauc-002, watchdog-009, ota-003/005/006/007 — OTA 4건은 nRF Connect SDK 전용 `dfu_target`에서
`flash_img`/`boot_request_upgrade`로 이식)은 n=3 재생성했다. 현재 채점기가 거부한 비위반 변형 22개 중 14개는 체크가
정상 변형을 거부한 것이라 완화했고, 8개는 리뷰어가 틀리고 체크가 맞았다(숨은 테스트로 확인).
non-UTF-8 펌웨어 출력이 `evaluate()`를 죽이던 문제도 고쳤다(`errors="replace"`).

**재채점.** `n*-rescored-8` **95.1% [93.4, 96.4]** (95.9 / 94.8 / 94.8, 안정성 92.5%). 재채점에서 결과가 바뀐 5건을
모두 읽었다. power-mgmt-005 n3는 실제 컴파일 오류(`dev_a`를 정의 전에 `DEVICE_GET`), ota-003/005 n2는 재생성 답이
통과. 나머지 둘은 체크 오류라 고치고 해당 답만 다시 평가했다: ota-005는 상태 이름 조회 테이블의 `case OTA_IDLE:`를
IDLE 핸들러로 읽었고 한 번만 도는 플래그 가드를 재진입으로 봤으며, power-mgmt-008은 `pm_state_force()` 실패 분기의
`k_timer_stop`에서 멈췄다. 두 체크 모두 negative를 추가했고, 위반 세트(5′·hold-out)에 대한 판정은 하나도 바뀌지 않았다.
`verify_results.py` 세 실행 모두 문제 없음. 레벨별: 정규식 전용 100%(80건), 컴파일 전용 91.3%(104건), 실행 95.2%(83건,
숨은 테스트 46건 95.7%). 비공개 91.7%, 공개 95.9%.

### 6a단계 — ESP-IDF·STM32 HAL 실제 빌드 (완료, 2026-12-10)

**전에는.** ESP-IDF는 호스트에 `IDF_PATH`, STM32는 `STM32_HAL_PATH`가 있어야 L1이 돌았는데 어떤 벤치마크 실행에도
없었다. 그래서 20개 케이스 전부 L1·L2가 자동 통과였다. 기존 ESP 경로는 답을 케이스 디렉터리(`main/main.c`)에 직접
쓰고 있었고, STM32는 `gcc -c`로 컴파일만 하고 링크하지 않았다.

**ESP-IDF.** Espressif 공식 이미지(`espressif/idf:v5.4.1`)에서 임시 프로젝트를 만들어 `idf.py build`(ESP32, ccache
볼륨). 같은 이미지에 Espressif QEMU가 있어 레퍼런스 주 경로가 실제로 도는 3건(gpio, timer, nvs)은 L2에서 실행하고
panic(`Guru Meditation`, `abort()`, assert 실패 등)이면 실패. 나머지 7건은 QEMU에 해당 하드웨어가 없어(Wi-Fi, BT,
I2C/SPI 장치, ADC, deep sleep) `l2_skip`. esp-ble-001은 Bluetooth를 켜는 `sdkconfig.defaults`가 없어 레퍼런스가
빌드되지 않던 결함이라 추가했다. 메타데이터 `sdk_version`을 5.3 → 5.4로 맞췄다.

**STM32 HAL.** `docker/stm32/Dockerfile`(`embedeval-stm32`): STM32F407VG, HAL v1.8.6, CMSIS device v2.6.12,
FreeRTOS V11.2.0, arm-none-eabi-gcc. HAL·LL·FreeRTOS를 미리 라이브러리로 빌드해 두고 답을 컴파일+링크한다.
SysTick_Handler(답이 정의하지 않을 때)와 FreeRTOSConfig.h를 환경이 제공한다. GCC 14 기본값처럼 암시적 선언 등은
오류로 처리한다. 실행(Renode)은 아직 없다 — 컴파일 전용(C).

**프롬프트.** 버전을 안 밝혀 생긴 Zephyr 4.1/4.2 문제를 반복하지 않도록 runner가 ESP-IDF에는
`Target: ESP32, ESP-IDF v5.4`, STM32에는 칩·HAL·FreeRTOS 버전과 환경이 제공하는 것을 덧붙인다.
stm32-freertos-001은 이미지에 없는 CMSIS-RTOS v2 래퍼를 허용하고 있어 네이티브 API로 고쳤다. 20건 모두 n=3 재생성.

**결과.** 레퍼런스 20건 모두 전체 통과. 재생성 답 60개 중 59개 통과, 실패 1개(esp-adc-001 n2)는 프롬프트가 요구하지
않은 `adc_oneshot_del_unit()`을 요구하던 체크 탓이라 지웠다. Sonnet 5.5 `n*-rescored-9` **95.1%**(변화 없음).
정규식 전용 케이스는 80 → 60건.

**핵심 발견: 빌드만으로는 검출률이 오르지 않는다.** hold-out 위반(리뷰 확인분)을 새 채점기로 다시 쟀더니 ESP-IDF
34.6% → 34.6%(130개), STM32 45.5% → 45.5%(132개)로 새로 잡힌 위반이 0개였다. 이 위반들은 잘못된 핀, 빠진 오류 처리,
틀린 값처럼 컴파일되고 죽지도 않는 코드다. 이 영역에 필요한 것은 컴파일러가 아니라 동작 검증(숨은 테스트)이고,
QEMU/Renode에서 돌아가는 케이스가 적어 그 여지도 작다. (hold-out 세트는 측정에만 썼고 구멍은 막지 않았다.)

### 7단계 — 공백 도메인 신설 (완료, 2026-12-10)

**무엇을.** 감사 보고서가 0~3건이라고 지적한 도메인 5개를 카테고리로 추가하고 각 4건(공개 3, 비공개 1), 모두 20건을
처음부터 숨은 Ztest로 채점되게 만들었다. 전부 native_sim에서 돌고 검증 레벨 F다.
- `can-bus`: RX 필터·디스패치, DBC 신호 패킹(Intel/Motorola, 부호, 스케일, 반올림·클램프), 손으로 짠 ISO 15765-2
  송신기(FC/BS/STmin/Wait/N_Bs), 하트비트 소비자. Zephyr 4.1 CAN loopback 컨트롤러로 숨은 테스트가 상대 노드를 맡는다.
- `modbus`: RTU CRC·프레임 검증, RTU 서버 핸들러(FC 01/03/04/05/06/10, 예외 코드, 브로드캐스트), t1.5/t3.5 프레임
  구분, Modbus TCP 클라이언트(MBAP 검증).
- `control-dsp`: PID(포화·anti-windup·측정값 미분), Q15 FIR(정확한 누산·반올림·포화), 정확히 수렴하는 정수 EMA,
  드리프트 없는 주기 PI 속도 루프(플랫폼 함수를 테스트가 모터 모델로 구현).
- `fault-diagnosis`: CFSR/HFSR 디코딩, 예외 스택 프레임 언와인딩(EXC_RETURN, FP 프레임, xPSR bit 9), warm reset을
  견디는 crash record, 스레드 스택 여유 모니터.
- `register-driver`: 데이터시트식 레지스터 맵으로 타이머, FIFO UART, I2C 마스터, SPI NOR 드라이버. 레지스터 접근
  함수를 테스트가 주변장치 동작 모델로 구현해 W1C RMW, 예약 비트 훼손, BUSY 중 설정, 무한 폴링 등을 잡는다.

**검증.** 레퍼런스 20건이 전체 채점기를 두 번씩 통과, 심은 버그 172개 전부 빌드 후 숨은 테스트에서 실패, 케이스마다
의도적으로 다르게 쓴 정답 2개(40개)도 모두 통과. 어설션마다 근거가 된 프롬프트 문장이나 표준(Modbus 사양, ISO
15765-2, ARMv7-M ARM)을 주석으로 달았다. 채점되지 않는 프롬프트 문장 1개(control-dsp-002의 delay line 구현 방식)는
삭제했다.

**결과.** Sonnet 5.5 n=3에서 60개 중 59개 통과. 실패 1개(can-bus-002 n2)는 직접 정의한 `sign_extend()`가 Zephyr
`sys/util.h`와 충돌한 컴파일 오류로 실제 모델 실패다. 287건 기준 **95.4%** (`n*-rescored-10`, 95% CI 93.7–96.6%).

**핵심 발견: 명시적 프롬프트로는 새 도메인도 변별력이 없다.** 프로토콜·제어·레지스터 지식(경계값, 반올림, 바이트
순서, W1C 등)을 숨은 테스트로 꼼꼼히 찔러도 Sonnet 5.5는 거의 다 맞혔다. 이 모델이 틀리는 것은 도메인 지식보다
툴체인·SDK 표면(Kconfig, 클럭 매크로, 이름 충돌)이다. 변별력을 원하면 남은 레버는 과제 형식이다: 요구사항을 다
적지 않는 암묵 프롬프트, 기존 코드 수정·디버깅, 멀티파일.

### 8단계 — 과제 형식 다양화 (완료, 2026-12-10)

**하네스.** `CaseMetadata.task_format`(generate/implicit/fix/extend)을 추가하고 결과마다 기록해 리더보드에
*Task Format Breakdown* 섹션을 만들었다. 케이스의 `context/` 아래 .c/.h를 빌드의 `src/`에도 복사하도록 바꿔
(`_prepare_build_dir`) 기존 프로젝트 파일이 답과 함께 빌드된다. fix 케이스의 `context/main.c`(고칠 원본)는 답으로 대체된다.

**케이스 22건** (공개 17, 비공개 5, 전부 숨은 테스트, 레벨 F):
- **fix 8건:** 그럴듯한 펌웨어 파일과 현장 버그 리포트(로그·증상)만 주고 버그 위치는 말하지 않는다. 4건은 독립 버그
  2개(하나만 고치면 실패). 엣지 인터럽트 + FIFO 미배수, 49.7일 wrap, 링버퍼 경계 + full/empty, DMA 버퍼 소유권 +
  토큰 누수, W1C RMW + FIFO pop 순서, 고정소수점 오버플로, 와이어 포맷 엔디언 + 부호 확장, ISR에서 찢어지는 64비트
  타임스탬프. 수정 안 한 원본이 항상 negative로 실패한다.
- **implicit 8건:** 동작 조건만 주고 방어책은 적지 않는다. 플래시 쓰기 중 임의 단계 전원 차단, 잡음·적대적 직렬
  링크, 버스 오류 없이 교체되는 센서, wrap보다 긴 정전, 20 kHz ISR과 굶는 스레드, 신뢰할 수 없는 UDP 요청, 태스크
  하나가 멈출 수 있는 워치독, 몇 시간 포화되는 히터. 테스트는 조건에서 반드시 따라 나오는 성질만 보고 메커니즘은
  강제하지 않는다.
- **extend 6건:** 2–5개 파일로 된 작은 프로젝트(버퍼 풀 소유권, 버스 락, 이벤트 버스, 전원 참조 카운트, 태스크
  워치독, Q 포맷 라이브러리)에 모듈 하나를 추가. 규칙은 헤더 주석에만 있고, 제공 코드가 실행 중 위반을 센다.
- 검증: 레퍼런스 두 번씩 통과, 심은 버그 132개 전부 실패, 케이스마다 다른 정답 2개(일부 3개) 통과.

**결과.** Sonnet 5.5 n=3 **66/66**. 첫 채점의 실패 1건(threading-044 n1)은 유효한 `k_poll()`에 필요한
`CONFIG_POLL`이 prj.conf에 없던 케이스 결함이라 고치고 재채점했다. 309건 기준 **95.7%** (`n*-rescored-11`,
95% CI 94.2–96.8%).

**해석.** 작성 에이전트들이 "강한 모델도 틀릴 것"으로 본 함정(재시도 루프로는 ISR에서 못 고치는 찢어진 읽기,
CRC 실패 후 다음 프레임까지 버리는 파서, 출력 범위로 적분기를 자르는 anti-windup 등)을 Sonnet 5.5는 전부 피했다.
단일 파일·수백 줄 규모 과제로는 이 모델의 천장에 닿았다. 단, 케이스를 Claude 에이전트가 썼기 때문에 Claude가
상상할 수 있는 함정만 들어 있을 수 있고, 다른 모델 계열로 확인하지 않았다(사용자 결정으로 비-Claude 제외).
남은 변별 수단은 과제 규모(수천 줄 코드베이스, 에이전트형 디버깅)나 다른 모델과의 비교다.

### 10단계 — 새 모델(Opus 5.6·Sonnet 5.6) 대비 평가 방법 재점검 (구현 완료, 2026-12-22)

**계기.** Opus 5.6과 Sonnet 5.6이 나왔다. 두 모델은 기본 effort가 `medium`이고, sampling 파라미터를 거부하며,
보안 분류기가 정상 요청도 거절할 수 있고, 거절된 요청을 다른 모델이 대신 답하게 하는 기능이 있다. 기존 하네스는 이
네 경우를 전부 "모델이 틀렸다"로 기록했다.

**고친 것.**
- **Linux 30건 실제 빌드** (`linux_check`, `docker/linux`). Haiku 5.5가 Zephyr 234건 중 30건을 빌드에서 틀리는 동안
  embedded-linux 55건에서는 0건이었는데, 빌드 단계가 없었기 때문이다. linux-driver-016은 레퍼런스부터 존재하지
  않는 `reset_control_get()`을 호출했다. 레퍼런스에 컴파일 오류 182개를 심으면 기존 정규식 체크는 120개(66%)를
  통과시켰고, 새 게이트는 전부 잡는다. 커널 버전을 프롬프트에 적은 10건은 재생성이 필요하다.
- **메모리 오류 검출.** native_sim에서 실행하는 케이스를 AddressSanitizer로 빌드한다. 실행 중 실제로 버퍼를 넘은
  변이 12개 중 6개가 숨은 테스트까지 전부 통과하고 있었다. UBSan은 `1 << 31` 같은 정상 관용구도 잡아 쓰지 않는다.
- **무효 표본 분리.** API 오류·타임아웃·이미지 누락·체크 크래시·다른 모델의 답은 `invalid_reason`으로 점수에서
  빼고 개수를 보고한다. 거절은 실패로 세되 따로 표시한다. 연속 10건이 무효면 실행을 멈춘다.
- **effort 고정** (`claude-code://claude-opus-5-6@high`). 보내지도 않으면서 0.0으로 기록하던 `--temperature`는 거부한다.
- **통계.** 케이스를 표본 단위로 한 신뢰구간(Sonnet 5.5 [96.1, 99.0], Haiku 5.5 [83.2, 89.6]), 슬라이스의
  pass@n → pass@1, 모델 간 짝지은 차이와 순열 검정, 검출 가능한 최소 차이.
- **리더보드.** 저장소 안에서 생성된 옛 결과 4개 모델을 순위에서 분리.

**남은 것.** 신규 모델 n=3 실행(호스트). Sonnet 5.5가 98.1%라 단일 파일 과제로 5.6 세대를 변별하기는 어렵다.

## 진행 상황

| 단계 | 상태 | 비고 |
|---|---|---|
| 0 | 완료 (2026-12-07) | 체크 15케이스 수정 + L2 키워드 재생성, Sonnet 5.5 재채점 78.5% (기존 체크 71.7%). /tmp 빌드 디렉터리 누수 수정 |
| 1 | 완료 (2026-12-07) | `verification.py`, 리더보드 "Verification Level Breakdown", `list`/`categories` 레벨 표시, `embedeval leaderboard`(tracker만으로 재생성). 5개 모델 전부 소급 적용. 주의: 예전 모델의 D 레벨 판정은 문구 키워드가 있던 시절 결과라 실행 slice가 특히 낮게 나온다 |
| 2 | 완료 (2026-12-07) | 2a: `l1_skip` 36건 제거(78.4%). 2b: L2 QEMU 실행 + `ZEPHYR FATAL ERROR` 판정, 35케이스 수정·이동(78.2%). 2c: Kconfig 조각을 Zephyr Kconfig로 판정(76.0%). 2d: DT overlay를 실제 보드 DT에 병합해 판정, 106개 프롬프트의 잘못된 `Target board: native_sim` 제거 후 재생성(75.0%). 2d 재채점에서 결과가 바뀐 케이스를 읽다가 정상 코드를 떨어뜨리는 체크 5개를 더 찾아 고침(같은 생성물 기준 77.2%, 다음 재채점에 반영) |
| 3 | 완료 (2026-12-07) | 숨겨진 Ztest 하네스(레벨 F): 공개 41 + 비공개 4건, 전부 참조 통과·결함 변이 검출 증명. 바뀐 프롬프트 36건 재생성 후 재채점 79.4% (2d 75.0%). 남은 D 레벨은 출력 전용 데모나 에뮬레이터가 경로를 못 돌리는 케이스(사유는 3단계 절) |
| 4 | 하지 않음 | 사용자 결정 (2026-12-07): 비-Claude 대조군 없이 진행 |
| 5 | 완료 (2026-12-08) | 실패 전수 판독 → 케이스 결함 56건 수정, 96.9% [95.4, 97.9]. 라벨은 유지하고 풀이율을 별도 보고(`docs/SOLVE-RATES.md`) |
| 5′ | 완료 (2026-12-09) | 거짓 통과 감사: 위반 2,628개 심기, 결함 59건 수정, 안전 구멍 2회 강화. 검출률 46.7% → 68.5%(같은 세트 기준). Sonnet 5.5 94.9% [93.1, 96.2] |
| 5″ | 완료 (2026-12-10) | hold-out 위반 3,223개로 재측정: 처음 보는 버그 57.8%(감사 전 41.4%, 안전 78.8%). 세트는 측정 기준으로 보존(사용자 결정). 결함 34건 수정, 과엄격 체크 14개 완화, 11건 재생성. Sonnet 5.5 95.1% [93.4, 96.4] |
| 6a | 완료 (2026-12-10) | ESP-IDF(Docker `idf.py` + QEMU 3건)·STM32(컴파일+링크) 실제 빌드, 20건 재생성. 95.1% 유지. hold-out 검출률은 변화 없음(ESP 34.6%, STM32 45.5%) — 부족한 건 동작 검증 |
| 7 | 완료 (2026-12-10) | 신규 도메인 5개(CAN·Modbus·제어/DSP·고장 진단·레지스터 드라이버) 20건, 전부 숨은 테스트. Sonnet 5.5 59/60, 전체 95.4% (287건). 명시적 프롬프트로는 변별력 없음 |
| 8 | 완료 (2026-12-10) | 과제 형식 22건(fix 8, implicit 8, extend 6), task_format 기록·리더보드 섹션. Sonnet 5.5 66/66, 전체 95.7% (309건) |
| 9 | 완료 (2026-12-11) | Haiku 5.5 실행 중 하네스 오염 발견: `claude -p`가 저장소 안에서 돌아 CLAUDE.md·메모리·(도구 사용 시) 케이스를 봄. 격리(빈 cwd, 도구·설정·시스템 프롬프트 없음) + 형식 중립 재시도 + 원문 응답 보존 후 두 모델 전부 재생성. 실패 전수 판독 3회로 체크 결함 약 200건 수정, 프롬프트 누락 규칙 2개 명시(심볼이 실제 적용돼야 함, MCUboot 조각은 앱·MCUboot 양쪽에 적용). Sonnet 5.5 98.1% [97.0, 98.8], Haiku 5.5 86.7% [84.4, 88.8] (n=3, 309건). 이전 claude-code 결과는 전부 오염 — 참고용 |
| 10 | 구현 완료 (2026-12-22) | 새 모델 대비 방법 재점검: Linux 30건 실제 빌드, ASan 메모리 검사, 무효·거절 표본 분리, effort 고정, 군집 신뢰구간과 짝비교, 오염된 결과 분리. Opus 5.6·Sonnet 5.6 실행은 호스트에서 |
| 11+ | 대기 | 다음 방향은 사용자 결정 |
