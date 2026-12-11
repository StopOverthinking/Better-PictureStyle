# Picture Bridge v1.1 ↔ canon-pf3-studio 기술 비교 분석 및 발전 제언

- 작성일: 2026-12-09
- 문서 상태: 작성일 시점의 분석 기록입니다(이후 코드 변경은 반영하지 않음). 현재 Track B 규칙 · 명령은 [`AGENTS.md`](../AGENTS.md) 를 따릅니다.
- 비교 대상
  - **Picture Bridge v1.1** — GitHub `Limetoniccc/Picture_Bridge`, 제작자 LimeT, MIT 라이선스. 이하 **PB**.
    분석에 쓴 소스: `pf3_native.py`, `canon_fit.py`, `canon_render.py`, `xmp_bridge.py`, `lut_classifier.py`,
    `raw_strength.py`, `lumix_export.py`, `app.py`, `README.md`, `CHANGELOG.md` (로컬 사본, 이 저장소에는 넣지 않음).
    `lut.py`, `photo_loader.py`, `i18n.py`, `preview.py`, `cli.py`, `tests/` 는 분석 사본에 없어서 PB README에 적힌 내용만 인용합니다.
  - **canon-pf3-studio** (이 저장소) — [`template/`](../template/README.md) + [`studio/`](../studio/README.md) + `camera-register/`.
- 범위 제한: `camera-register/` 와 `studio/camera_install/` 의 **소스 코드는 열어 보지 않았습니다**.
  카메라 등록과 관련해서는 [`README.md`](../README.md), [`skills/canon-pf3-lut-workflow/SKILL.md`](../skills/canon-pf3-lut-workflow/SKILL.md),
  [`studio/README.md`](../studio/README.md) 같은 문서에 적힌 사실만 인용합니다.
- 제품 방침: 이 문서는 기술 분석 문서입니다. 무엇을 만들고 만들지 않을지는 [`docs/product-direction.md`](product-direction.md)가 정하며,
  6장 제언에는 그 방침 기준의 채택 / 비채택 상태가 표기되어 있습니다.

> **근거 등급 표기**
> - **[코드]** — 소스 코드에서 직접 확인한 사실(파일·줄 번호 표기)
> - **[문서]** — README / CHANGELOG / SKILL 등 문서에 적힌 사실(재현 실험은 하지 않음)
> - **[가설]** — 정황 근거는 있지만 실험으로 확인되지 않은 추론. 6장 P0의 실험으로 확인해야 함

---

## 1. 요약 (Executive Summary)

### 1.1 핵심 결론

**두 프로젝트는 같은 Canon DLL(`EdsCFParse.dll`)과 같은 21개 PF3 속성 스키마에서 출발했습니다. 그러나 "색감을 어디에 기록하느냐"와 "누구에게 보이도록 하느냐"는 정반대입니다.**

| | Picture Bridge v1.1 | canon-pf3-studio |
|---|---|---|
| 색감을 기록하는 곳 | **편집 속성** — `0x40001021`/`0x40001029`(19항 3차 다항식) + `0x40001065`(12-knot 후처리 커브) | **33³ 테이블** — `0x40001070`/`0x40001071`(12-bit) |
| 33³ 테이블 | 의도적으로 **identity** (색감을 두 번 적용하지 않으려는 목적) | 색감 LUT ∘ 베이스 테이블을 **직접 합성** |
| 1차 타깃 | **데스크톱 DPP(DPP4Lib) 현상 결과** | **카메라 바디** (JPEG / 실시간 표시) |
| 실증 수준 | DPP4Lib 실제 현상으로 확인(단일 픽스처 RGB MAE 3.78/255). `camera_tested: False` | EOS R7 / RP / R8 실기 등록 검증. **PF3를 DPP4에 실제로 로드한 검증은 없음** |

- 공통 조상: `studio/` 의 upstream은 `LvClFER/Lut-to-Canon-Picture-Style` 입니다([`studio/UPSTREAM_INFO.md`](../studio/UPSTREAM_INFO.md)).
  PB README도 같은 저장소를 "API research reference"로 명시합니다 **[문서]**.
  그래서 `0x4000100D = b"UD "`, `0x4000100C = 01 00`, 스타일 ID 표, DLL 시그니처가 글자 단위로 같습니다 **[코드]**.
- PB는 v0.5에서 "**DPP가 LUT 전용 테이블을 무시한다**"는 관찰을 근거로 테이블을 비우고 편집 속성으로 옮겼습니다 **[문서]**.
  이 저장소는 반대로 테이블에만 기록하고 카메라 실기에서 검증했습니다.
  따라서 **서로 상대의 맹점이 그대로 자신의 리스크가 됩니다**(2.5절 교차 리스크).
- 가장 시급한 제언은 **P0: 생성한 PF3를 DPP4Lib에 실제로 로드해 검증하는 도구와, DPP4 ↔ 카메라 교차 실증 실험**입니다.

### 1.2 한눈에 보는 종합 비교표

| 항목 | Picture Bridge v1.1 | canon-pf3-studio |
|---|---|---|
| 목적 | CUBE/XMP ↔ PF3/XMP/CUBE 범용 변환기 | Lightroom 룩 → Canon 33³ LUT PF3 정밀 재현 + 편집기 + 카메라 등록 |
| PF3 직렬화 | `EdsCFParse.dll` (사용자 설치 PSE), 21속성 전부 씀 → 전부 읽어 대조 | 같은 DLL. 템플릿은 [`pf3io.py`](../template/_work/scripts/pf3io.py), Studio는 [`canon_engine.py`](../studio/canon_engine.py) |
| 색 모델 | 19항 3차 RGB 다항식(상수항 없음) + 채널별 12-knot 커브 | 33³ 3D LUT (기본) / 톤커브 9점 + 6축 + 특정색 ≤12 (보조 `--native`) |
| 피팅 데이터 | 입력 LUT 자체를 샘플링 (17³ 격자 + 회색 129단계 × 8) | 실제 Lightroom 렌더: Hald CLUT + RAW/TIFF 4쌍 |
| 오차 지표 | RGB MAE / p95 / max (단위 /255, 18³ 오프셋 격자) | ΔE2000 (leave-one-image-out) |
| 입력 | `.cube`, `.xmp`(크리에이티브 프로필 RGBTable / 현상 프리셋 근사) | `.cube`, Hald 이미지, Lightroom TIFF 내보내기, Canon RAW |
| 출력 | `.pf3`, `.xmp`(32³ RGBTable), `.cube`(33³ sRGB / LUMIX) | `.pf3` (LUT 434,511 B / Native), `.canonstyleproject` |
| 프리뷰 | **생성한 PF3를 DPP4Lib에 로드**해 현상 (`DppSetPictureStyleFile` + `0x20301=255`) | DPP4Lib로 **기본 스타일 enum**만 현상하고 그 위에 Python/Pillow로 LUT 합성 |
| 카메라 실기 | 미검증 (`camera_tested: False`) | EOS R7 (`camera-register/`), EOS RP / R8 (`studio` Send to Camera) |
| GUI | Tkinter, 4개 국어 | PySide6, 영문 UI |
| 배포 | 소스 ZIP (+ `build_windows.bat`로 EXE 빌드 가능) | Track A 단일 EXE · Track B 단독 ZIP, 저장소는 `setup.ps1` 로 환경 준비 |
| Python | 3.10+ 64-bit | 3.12 |

---

## 2. PF3 바이너리 생성 원리와 기술적 분기점 (핵심)

### 2.1 공통 기반

#### (1) 직렬화 엔진과 API **[코드]**

두 프로젝트 모두 사용자가 설치한 Canon Picture Style Editor(PSE)의 `EdsCFParse.dll` 을 `ctypes.WinDLL` 로 불러 같은 API 시퀀스를 사용합니다.

```
EdsCfpInitialize → EdsCfpCreateRef(path[mbcs], disposition, access, &ref)
  쓰기: disposition=1 (CREATE_ALWAYS), access=1 (WRITE)
  읽기: disposition=2 (OPEN_EXISTING), access=0 (READ)
→ EdsCfpSetPropertyData × 21 → EdsCfpReflectProperty   (직렬화 + Canon 체크섬 계산)
→ (재열기) EdsCfpGetPropertySize / EdsCfpGetPropertyData 로 라운드트립 대조
→ EdsCfpRelease → EdsCfpTerminate
```

- PB: `pf3_native.NativeSerializer` (`_NATIVE_LOCK = threading.RLock()`)
- 이 저장소: [`studio/canon_engine.py` `EdsCFParse`](../studio/canon_engine.py#L682) (`_EDS_CFP_LOCK = threading.RLock()`),
  [`template/_work/scripts/pf3io.py`](../template/_work/scripts/pf3io.py#L38) `write_all` / `read_all`
- 양쪽 모두 DLL 초기화가 프로세스 전역 상태라서 호출 세션을 전역 락으로 직렬화합니다.
- PB는 비 ASCII 경로 문제를 피하려고 ASCII 임시 경로(`CLBPf3_*`)에 쓰고, 헤더와 전체 속성 라운드트립이 통과한 뒤에만 `os.replace` 로 원자적으로 교체합니다.
  템플릿의 `pf3io.write_all` 은 `_work` 밖에는 쓰지 않도록 막는 assert를 둡니다.

#### (2) 21개 속성 스키마와 크기 **[코드]**

PB `pf3_native.SIZES` 와 [`studio/canon_engine.py` `PROPERTY_ORDER` (L51–60)](../studio/canon_engine.py#L51) 은 **순서와 크기가 완전히 같습니다**.

| # | 속성 ID | 크기(B) | 코드로 확인되는 의미 / 사용 |
|---|---|---:|---|
| 1 | `0x00000114` | 4 | 베이스 Picture Style ID (LE u32) |
| 2 | `0x00000115` | 32 | 기본 파라미터: offset 0 = contrast, 4 = sharp_strength, 8 = saturation, 12 = color_tone, 24 = fineness, 28 = threshold (LE i32, [`modify_basic_0115`](../studio/canon_engine.py#L437)) |
| 3 | `0x40001002` | 32 | 스타일 이름. ASCII 최대 31자 + NUL 패딩 |
| 4 | `0x4000100A` | 64 | 의미가 코드에 적혀 있지 않음 (PB / Studio 생성 베이스는 0, 템플릿은 PSE 원본 값을 유지) |
| 5 | `0x40001021` | 240 | PB: 3×20 int32 16.16 고정소수점 = 채널당 19항 계수 + 패딩 1 |
| 6 | `0x40001029` | 240 | PB: `0x40001021` 과 같은 값 |
| 7 | `0x40001019` | 300 | 3채널 × 25 u32 커브 블록 (PB: 2점 중립 커브) |
| 8 | `0x40001018` | 300 | 같은 형식 (PB: 2점 중립 커브) |
| 9 | `0x40001065` | 300 | 3채널 × (점 개수 + 최대 12쌍) → PB: 12-knot 후처리 커브 / 템플릿 `--native`: 톤 커브 |
| 10 | `0x40001061` | 512 | 6축 색 조정 (128 i32, 축 n의 조정값은 i32 offset `16 + 21n`, [`native_model.build_axes`](../template/_work/scripts/native_model.py#L108)) |
| 11 | `0x40001062` | 512 | `0x40001061` 과 같은 값 |
| 12 | `0x40001023` | 8 (가변) | 특정색 리스트. 비어 있으면 `(1, 0)` 8 B. 항목이 늘면 21-int stride로 커짐 |
| 13 | `0x4000102B` | 8 (가변) | `0x40001023` 과 같은 값 |
| 14 | `0x40001008` | 456 (가변) | BE 16.16 색 조정 레코드 (헤더 `0x00100004`, 레코드당 18×u32 = 72 B, 끝 `0xFFFFFFFF`). 6축만 있으면 16 + 6×72 + 8 = **456 B** |
| 15 | `0x40001012` | 4 | 의미가 코드에 적혀 있지 않음 |
| 16 | `0x40001070` | **215,628** | 33³ 12-bit 테이블 A |
| 17 | `0x40001071` | **215,628** | 33³ 12-bit 테이블 B |
| 18 | `0x4000100D` | 3 | `b"UD "` (사용자 정의 표식) |
| 19 | `0x4000100C` | 2 | `01 00` (포맷 버전) |
| 20 | `0x40001011` | 4 | 의미가 코드에 적혀 있지 않음 |
| 21 | `0x40001080` | 4 | 의미가 코드에 적혀 있지 않음 |

- 33³ 테이블 형식: `<HHH>` 헤더 `(12, 3, 33)` 6 B + 33³ × 3채널 × u16 = 6 + 35,937 × 6 = **215,628 B**.
  인덱스는 `((r·33 + g)·33 + b)` 로 R이 가장 바깥, B가 가장 안쪽이며, 값 범위는 0–4095입니다
  ([`validate_canon_table`](../studio/canon_engine.py#L395), [`pf3io.table_to_array`](../template/_work/scripts/pf3io.py)).
- 21개 페이로드 크기의 합은 **434,281 B** 이고, 실제 파일은 **434,511 B** 입니다(차이 230 B = 봉투 헤더 12 B + 속성 컨테이너·체크섬).
- 봉투 헤더: 앞 8 B = `00 00 30 00 50 53 50 00` (`"PSP"` 는 오프셋 4..7), 오프셋 8..12 = BE 길이 = 파일 크기 − 12.
  Picture Style Editor 가 저장한 Standard 베이스(`template/_work/ref_pf3/PSE_Standard.pf3`)로 이 규칙을 확인했습니다: 434,511 B, 선언 길이 434,499.
  PB의 `validate_envelope` 와 이 저장소의 `bytes[4:7] == b"PSP"` 검사는 같은 사실을 서로 다른 방식으로 확인하는 것입니다.

#### (3) Style ID **[코드]**

| 스타일 | ID |
|---|---|
| Standard | `0x81` |
| Portrait | `0x82` |
| Landscape | `0x83` |
| Neutral | `0x84` |
| Faithful | `0x85` |
| Fine Detail | `0x88` |

PB `STYLE_IDS`, [`studio/canon_engine.py` `PICTURE_STYLE_IDS`](../studio/canon_engine.py#L72), [`studio/canon_dpp_worker.py` `PICTURE_STYLES`](../studio/canon_dpp_worker.py#L53) 의 값이 모두 같습니다. 세 곳 모두 `0x86`·`0x87` 은 정의하지 않습니다.
기본 베이스는 PB가 `Neutral`(0x84), 템플릿이 `Standard`(0x81)입니다.

#### (4) 이름 필드 `0x40001002` **[코드]**

양쪽 모두 `name.encode("ascii", errors="replace")[:31]` 을 NUL로 채워 32 B로 만듭니다.
PB GUI는 여기에 `_PB` 접미사를 31자 안에서 한 번만 붙입니다(`app._name_with_pb_suffix`). 템플릿은 31자를 넘거나 ASCII가 아닌 이름을 거부합니다([`build_pf3.py` L25](../template/_work/scripts/build_pf3.py#L25)).

---

### 2.2 Picture Bridge 방식 — "편집 속성에 기록하고 테이블은 비운다"

#### (1) 동기 (v0.5) **[문서]**

PB CHANGELOG v0.5와 README "What changed in v0.5"의 기록을 정리하면 다음과 같습니다.

- 이전 익스포터는 33³ 테이블 두 개에 룩을 쓰고 편집 행렬·커브는 중립으로 두었는데, 보고된 DPP 워크플로우에서 룩이 나타나지 않았습니다.
- **상수 마젠타 테이블 프로브도 DPP가 무시**했습니다.
- 결론: 바이트 단위 직렬화 라운드트립만으로는 색 렌더링이 맞는다는 증거가 되지 않습니다.
- 대응: 룩을 "Canon 현상기가 소비하는 편집 가능한 3차 RGB 계수 + 후처리 커브"로 피팅하고, **두 테이블은 identity**로 둡니다("so the look is not also applied there").

#### (2) 속성 구성 (`pf3_native.make_properties`) **[코드]**

| 속성 | PB가 쓰는 값 |
|---|---|
| `0x114` | 베이스 스타일 ID (기본 Neutral) |
| `0x115` | 32 B 전부 0 (contrast·sharpness 등 0) |
| `0x40001021`, `0x40001029` | 피팅 계수 `CanonFit.matrix_bytes()`: `rint(coef × 65536)` → `<i4`, 3×20 |
| `0x40001019`, `0x40001018` | 중립 커브 `(2, 0,0, 255,255)` × 3채널 |
| `0x40001065` | 피팅 커브 `CanonFit.curve_bytes()`: 채널마다 `<25I` = `(12, x0,y0, …, x11,y11)` (0–255 정수) |
| `0x40001061`, `0x40001062` | `(2, 0)` + 504 B 0 → **6축 미사용** |
| `0x40001023`, `0x4000102B` | `(1, 0)` → **특정색 미사용** |
| `0x40001008` | 456 B 전부 0 |
| `0x40001070`, `0x40001071` | **identity 33³ 테이블** (2×2×2 identity Cube를 `make_canon_grid` 로 33³로 리샘플) |

출력 리포트에는 `native_roundtrip: True`, **`camera_tested: False`** 가 고정으로 들어갑니다.

#### (3) 피팅 알고리즘 (`canon_fit.fit_cube`) **[코드]**

- **기저**: 상수항이 없는 19항 3차 단항식입니다.
  - 1차 3개: r, g, b
  - 2차 6개: r², rg, rb, g², gb, b²
  - 3차 10개: r³, r²g, r²b, rg², rgb, rb², g³, g²b, gb², b³
- **후처리 커브**: 채널별 12개 knot, x = `[0, 15, 26, 38, 51, 64, 77, 102, 128, 166, 204, 255] / 255`. `np.interp` 로 선형 보간합니다.
- **학습 샘플**: 17³ = 4,913 격자점에 회색 129단계 × 8회 반복(1,032점)을 더해 총 5,945점. 회색축에 가중을 주는 효과가 있습니다.
- **목표**: `target_rgb = rgb·(1 − s) + clip(LUT(rgb), 0, 1)·s` (강도 s 블렌딩).
- **후보 2개**
  1. `matrix`: 커브를 identity로 두고 다항식만 피팅
  2. `matrix_and_curves`: 회색 knot에서 LUT 출력이 단조이면, 그 톤을 커브로 쓰고(양 끝을 0/1로 고정) 나머지 색상·채도를 다항식에 맡김
- **최적화**
  1. 커브의 역함수로 목표를 펼친 뒤 `lstsq` 로 초기값을 구합니다.
  2. **Gauss-Newton 12회**를 돌립니다: 채널별 `J = features × dCurve/dq`(±0.001 중앙차분), `(JᵀJ + 0.001·I)⁻¹ Jᵀ r`.
  3. 스텝 크기를 `1, 0.5, 0.25, 0.1` 순서로 줄여 가며 MSE가 감소하는 첫 스텝을 받아들입니다. 어떤 스텝도 MSE를 줄이지 못하면 조기 종료합니다.
  4. 제약 **`max|c| ≤ 32`** (int32 16.16에서 표현 가능한 범위 안쪽).
  5. 계수를 `1/65536` 단위로 양자화한 뒤 MSE로 두 후보 중 더 나은 것을 고릅니다.
- **검증**: 학습 노드와 겹치지 않는 18³ 오프셋 격자(`(i + 0.5)/18`, 5,832점)에서 RGB MAE / p95 / max(/255)를 계산합니다. ΔE가 아니라는 점은 코드 주석에 명시되어 있습니다.
- **한계(자체 문서)**: 비단조 변환, 불연속, 리프트된 블랙, 강한 국소 색상 변화에서는 피팅이 나빠집니다. 6축·특정색 속성은 쓰지 않습니다.
- **보고 수치** **[문서]**: 단일 픽스처(Neutral / 100 %)에서 held-out MAE 4.73/255, DPP 실제 현상 대비 MAE 3.78/255, p95 11/255.

---

### 2.3 canon-pf3-studio 방식 — "33³ 테이블에 직접 합성한다"

#### (1) 기본 산출물: 33³ LUT PF3 (정확히 434,511 B)

**템플릿 파이프라인** — [`template/_work/scripts/build_pf3.py`](../template/_work/scripts/build_pf3.py) **[코드]**

1. 베이스: `common.resolve_base_pf3()` (434,511 B — 사용자가 PSE 에서 저장한 `ref_pf3/PSE_Standard.pf3`, 없으면 설치된 `EdsCFParse.dll` 로 생성한 `ref_pf3/runtime_Standard.pf3`). 편집 속성(행렬·커브·6축 등)은 **베이스 값을 그대로 유지**합니다.
2. `0x40001002` = 제목, `0x114` = M 피팅 베이스의 ID(기본 Standard `0x81`), `0x115` = contrast / saturation / color tone만 0으로, sharpness는 템플릿 값 유지.
3. [`compose_tables`](../template/_work/scripts/build_pf3.py#L39): 각 테이블 `tb` 에 대해 `q12(monotone_own(q12(G(tb))))` 를 계산합니다.
   즉 **최종 LUT G를 템플릿 테이블 출력 위에 합성**하고, 채널별 단조 투영과 12-bit 양자화를 거칩니다.
   투영 전후 위반 수와 최대 변화량(8-bit)은 `compose_monotone_projection` 으로 기록됩니다.
4. [`make`](../template/_work/scripts/build_pf3.py#L49) 무결성 검사 → `reports/pf3_build.json` 의 `all_checks_pass`
   - 전 속성 재읽기 불일치 0
   - `inspect_pf3`, `validate_canon_table` × 2
   - `0x40001070` 재읽기 max abs = 0
   - 베이스 ID 일치, `PSP` 헤더
   - 두 테이블의 단조성 위반 0
   - 크기 == 434,511 B
   - SHA-256 재확인
5. G 자체는 [`build_lut.py`](../template/_work/scripts/build_lut.py)가 만듭니다: **G = q12(monotone(T ∘ M))**
   - M: Canon DPP 베이스 렌더(sRGB) → Adobe Standard(sRGB), 17³ 정규화 LUT
   - T: Adobe Standard → 타깃 룩, 33³ ([`build_T.py`](../template/_work/scripts/build_T.py), Hald 기반)
   - λ ∈ {0.5, 2, 8} 중 **leave-one-image-out ΔE2000** 이 가장 작은 값을 선택

**Studio** — [`studio/canon_engine.py` `export_pf3` (L856)](../studio/canon_engine.py#L856) **[코드]**

1. 베이스를 정합니다.
   - (a) SHA-256 화이트리스트(`VALIDATED_BASE_SHA256`)와 일치하는 로컬 검증 PF3, 또는
   - (b) [`generated_pf3_properties`](../studio/canon_engine.py#L732) 로 즉석 생성한 **identity 테이블 베이스**
2. 효과 스택을 순서대로 구성합니다: Recipe WB → Recipe Color → 사용자 LUT 레이어 → Creative(하이라이트/섀도·톤커브·6축·Chrome).
3. [`transform_canon_table_stack`](../studio/canon_engine.py#L416) 으로 `0x40001070` / `0x40001071` 의 각 노드를 순차 샘플링합니다. 레이어마다 불투명도로 블렌드하고 clamp한 뒤 12-bit로 반올림합니다.
4. `EdsCfpReflectProperty` 로 직렬화한 뒤 **크기가 434,511 B가 아니면 예외**를 던집니다("Do not register it", [L900](../studio/canon_engine.py#L900)).
5. 주의: (b) 생성 베이스는 `0x114`, `0x115`(0), 이름, `0x4000100D`, `0x4000100C`, 테이블만 채우고 **나머지 편집 속성(`0x40001021`/`29`, `0x40001019`/`18`/`65`, `0x40001061`/`62`, `0x40001008` 등)은 전부 0 바이트**입니다. Studio README도 이 베이스를 "experimental"로 표기합니다 **[코드/문서]**.

**카메라 실기 검증** **[문서]**

- **EOS R7**: `camera-register/` 흐름. EOS Utility 3.21.11.2 (`EdsCFParse.dll` 3.21.10.0), User Def. 1–3 ([SKILL.md](../skills/canon-pf3-lut-workflow/SKILL.md), [README.md §7](../README.md)).
- **EOS RP / EOS R8**: Studio의 Send to Camera 흐름("physically exercised", [`studio/README.md`](../studio/README.md)). 다른 바디는 실험 단계입니다.
- 등록 도구의 입력 규격은 **434,511 B, `PSP` 헤더, `0x40001070`/`0x40001071` 33³ 12-bit** 입니다([SKILL.md §2](../skills/canon-pf3-lut-workflow/SKILL.md), [`check_pf3.py`](../template/_work/scripts/check_pf3.py)).

#### (2) 보조 산출물: `--native` 모드

[`build_pf3.py` L83–](../template/_work/scripts/build_pf3.py#L83), [`native_model.py`](../template/_work/scripts/native_model.py), [`native_calib.py`](../template/_work/scripts/native_calib.py) **[코드]**

| 요소 | 속성 | 파라미터 |
|---|---|---|
| 톤 커브 9점 | `0x40001065` | x = `[0, 32, 64, 96, 128, 160, 192, 224, 255]`, y ∈ [0, 255], 3채널 동일 ([`build_curve`](../template/_work/scripts/native_model.py#L96), 최대 12점) |
| 6축 Hue/Sat | `0x40001061`, `0x40001062` | 중심 0/60/120/180/240/300°, ΔH ∈ [−30, 30], ΔS ∈ [−60, 60], ΔL = 0 |
| 특정색 | `0x40001023`, `0x4000102B` | 오차 가중 HSL k-means로 중심을 고름(색상 분리 ≥ 20°). 창 ±25° / S·L ±22. 반대 부호 채도 충돌 쌍은 제거. **최대 12개** |
| 레코드 | `0x40001008` | 6축 + 특정색을 BE 16.16 레코드로 생성 ([`build_1008`](../template/_work/scripts/native_model.py#L124)) |
| 테이블 | `0x40001070`, `0x40001071` | 에뮬레이터 `apply_native` 로 33³를 굽고(단조 투영) 템플릿에 합성 |

- 피팅: `scipy.optimize.least_squares` 로 **Lab 잔차**를 최소화합니다.
  - 정규화 ρ ∈ {0.003, 0.01, 0.03, 0.1} 는 기준 사진 LOO ΔE2000 으로 선택
  - 이미지당 6,000 샘플 + 9³ 격자(가중 0.3)
- 에뮬레이터는 **PSE가 구운 `0x40001070` 테이블**(`compare_0`, `profile_2` 참조 PF3, 저장소에는 없음)에 맞춰 보정됩니다(`native_calibration.json`).
  레코드 빌더는 바이트 단위로 같게 재직렬화되는지 확인합니다.
- `0x40001023`/`2B`/`1008` 이 가변 크기라서 파일이 434,511 B가 아닙니다(SKILL 예시 **437,151 B**).
  등록 도구 규격 밖이므로 EOS Utility로 직접 등록하는 용도이고, 비교·백업용 보조 산출물입니다 **[문서]**.

---

### 2.4 같은 스키마, 다른 기록 대상 — 분기점 정리

| 관점 | PB | 템플릿 LUT PF3 | 템플릿 `--native` | Studio |
|---|---|---|---|---|
| 룩 위치 | 다항식 + 커브 | 테이블 | 6축 + 특정색 + 커브 **및** 에뮬레이터로 구운 테이블 | 테이블 |
| 테이블 | identity | G ∘ 템플릿 | 에뮬레이터 ∘ 템플릿 | 스택 ∘ 베이스 |
| 편집 속성 | 피팅값 | PSE Standard 원본 | 피팅값 | 베이스 값 (생성 베이스면 0) |
| 크기 | 동일 스키마 (434,511 B 예상, 미확인) | 434,511 B | 가변 (예: 437,151 B) | 434,511 B |
| 무결성 | 헤더 + 전 속성 라운드트립 | 전 속성 라운드트립 + 단조성 + 크기 + SHA | 동일 (크기 제외) | 헤더 + 크기 |
| 표현력 | 매끄러운 전역 변환만 (국소 색상 변화 약함) | 33³ 해상도 안에서 임의 변환 | PSE 편집 공간 안 | 33³ 임의 |

> 템플릿 `--native` 산출물은 "편집 속성 + 그 결과를 구운 테이블"을 함께 담습니다. PSE가 저장하는 방식(편집 결과를 `0x40001070` 에 굽는 방식, `native_calib.py` 의 전제)과 같은 **일관형 하이브리드**입니다.
> PB 방식과 결합한 "LUT 테이블 + 다항식 근사" 하이브리드는 6장 P3에서 다룹니다.

---

### 2.5 핵심 교차 리스크 (미검증 가설)

#### (a) 이 저장소의 33³ LUT PF3가 데스크톱 DPP4에서 무시될 가능성 **[가설]**

- **정황 근거**
  - PB v0.5의 "LUT-only export가 DPP에서 무시됨, 상수 마젠타 프로브도 무시됨" 기록 **[문서]**
  - 이 저장소에는 생성한 PF3를 DPP4/DPP4Lib에 로드하는 코드 경로가 없습니다.
    `DppSetPictureStyleFile` 은 [`template/_work/scripts/dpp.py` L15](../template/_work/scripts/dpp.py#L15)에 **바인딩만 되어 있고 호출하는 곳이 없습니다** **[코드]**.
- **예상 증상**: DPP4에서 PF3를 적용하면 템플릿에 남아 있는 PSE Standard 편집 속성만 반영되어 **"그냥 Standard"** 처럼 보입니다.
  카메라 JPEG에서는 룩이 보이지만 DPP4로 RAW를 일괄 현상할 때는 룩이 사라집니다.
- **추가 위험 (Studio 생성 베이스)** **[가설]**: DPP가 편집 속성을 소비한다면, 편집 속성이 전부 0인 생성 베이스 PF3는 비정상 렌더(검게 나오거나 색이 무너짐)가 될 수 있습니다.
  PB v0.2에도 "zero-map black output을 피하려고 중립 커브·행렬을 추가"했다는 기록이 있습니다(단, 이 기록은 Windows 실검증 전 단계의 것이므로 약한 근거입니다).
- **불확실성**: PB의 관찰이 DPP4 GUI 앱인지 DPP4Lib standalone인지, 어느 버전인지가 명확하지 않습니다.

#### (b) PB의 identity 테이블 PF3가 실제 카메라 바디에서 룩이 거의 보이지 않을 가능성 **[가설]**

- **정황 근거**
  - PSE는 편집 결과를 `0x40001070` 에 구워서 저장합니다(이 저장소의 `native_calib.py` 가 바로 그 구운 테이블에 에뮬레이터를 맞춥니다) **[코드]**.
  - Studio의 Send to Camera는 "converted tables 두 개를 검증"합니다 **[문서]**. 즉 카메라 페이로드는 테이블에서 만들어진다고 볼 수 있습니다.
  - PB 자체도 `camera_tested: False` 입니다.
- **예상 증상**: 카메라에서 베이스 스타일(Neutral 등)만 적용되고 룩이 나타나지 않습니다.
- **불확실성**: 정상 EOS Utility 등록 과정에서 편집 속성으로부터 테이블을 다시 컴파일할 가능성은 배제되지 않았습니다.

#### (c) 결론

두 가설이 모두 맞다면 **"카메라용 PF3"와 "DPP4용 PF3"는 서로 다른 속성을 읽는 별개의 산출물**입니다.
현재 이 저장소는 카메라 쪽만, PB는 DPP 쪽만 실증되어 있습니다. 6장 **P0**의 실험 프로토콜로 2×2(파일 방식 × 소비자) 매트릭스를 채워야 합니다.

---

## 3. 입력 소스 · 색감 학습 · 편집 워크플로우 비교

### 3.1 Picture Bridge

#### `.cube`

`lut.py` 로 로드합니다(분석 사본에는 없음). 도메인(`domain_min/max`)을 지원합니다.

#### `.xmp` — 두 가지 경로를 엄격히 구분합니다 (`xmp_bridge.py`) **[코드]**

**① 크리에이티브 프로필 (`crs:RGBTable` + `crs:Table_<md5>`) — 정확한 디코드**

- 디코드 절차
  1. Adobe 고유 base85 알파벳(85자)으로 디코드합니다. 4바이트 LE 그룹 단위이며, 부분 블록도 처리합니다.
  2. 결과는 `[u32 압축 해제 크기] + zlib` 구조이므로 zlib을 풉니다.
  3. 본문 헤더 `<4I> = (1, 1, 3, n)`, n은 2–64.
  4. 값 = `nominal + delta (mod 65536)`, 여기서 `nominal = (i·65535 + n//2)//(n−1)`.
  5. 꼬리 메타데이터 primaries / gamma / gamut 를 읽습니다.
- 선언 색공간(sRGB / AdobeRGB / ProPhoto[Bradford D50→D65] / DisplayP3 / Rec2020, 전달함수 5종)을 **display sRGB 33³** 로 변환합니다.
- 보안 한도: XMP 16 MiB, 압축 해제 8 MiB, `<!DOCTYPE`/`<!ENTITY` 거부, 선언 크기 초과 팽창 거부.

**② 현상 프리셋 — display-sRGB 근사이며, Lightroom 엔진이 아닙니다**

- 지원 항목: Exposure(2^EV), Contrast(×0.70 기울기), Highlights / Shadows / Whites / Blacks / Parametric(휘도 가우시안 마스크), PV2012 포인트 커브(선형 보간), HSV Saturation / Vibrance, 8밴드 HSL(가우시안 σ = 23°), Color Grading / Split Toning.
- 미지원: 온도·틴트, 마스크, Clarity / Texture / Dehaze, 캘리브레이션, 렌즈, 그레인, **참조만 된 카메라 프로필 / Look**.
  미지원 항목은 경고로 표시하고, 의미 있는 조정이 하나도 없으면 변환을 거부합니다.
- PB README 스스로 "**Lightroom과 대조 검증되지 않음**", "정확히 역공학할 수 없음"이라고 밝힙니다 **[문서]**.

#### `lut_classifier.py` — 콘텐츠 기반 4분류 (creative / technical / hybrid / uncertain) **[코드]**

파일명·TITLE·주석은 쓰지 않고 **RGB 테이블 값만** 봅니다.

- **중립 램프 분석** (257점, 입력 도메인 고려)
  - 플래토: 정규화 휘도 ≤ 0.02 / ≥ 0.98 인 구간
  - `hard_dark` ≥ 0.075, `hard_bright` ≥ 0.12, `compressed` (어둠 + 밝음 플래토) ≥ 0.27
  - `steep`: 정규화 기울기 ×256 의 p90 ≥ 1.55
  - `strong_tonal`: 항등 대비 RMS ≥ 0.13
- **중립 틴트**: 0.18–0.82 구간에서 채널 스프레드 p85 ≥ 0.055 → `colored_neutral_ramp`
- **판정**
  - technical 신호(위 마커들의 3가지 조합 중 하나)가 있고 틴트도 있으면 **hybrid**, 틴트가 없으면 **technical**
  - 5³ 아핀 피팅 오차 ≤ 0.018, 비대각 ≥ 0.06, RMS ≤ 0.08 → "gamut 또는 saturation matrix", **uncertain**
  - 강한 플래토가 없고 RMS < 0.12 → **creative** (신뢰도 medium)
  - 그 밖 → uncertain
- **효과**: 내보내기를 막지 않습니다. RAW 강도 추천 버튼을 쓸 수 있는지만 바꾸며, 사용자가 수동으로 덮어쓸 수 있습니다.

#### `raw_strength.py` — RAW 1–5장 기반 안전 강도 추천 **[코드]**

- 절차
  1. rawpy로 카메라 WB, sRGB, 자동 밝기 OFF 조건으로 현상합니다.
  2. 480 px 썸네일로 줄이고 최대 30,000 px를 샘플링합니다.
  3. 강도 후보를 **100 % → 5 %까지 5 % 스텝**(20단계)으로 내려가며, **모든 사진**이 가드레일을 통과하는 가장 높은 강도를 고릅니다. 5 %도 통과하지 못하면 "검증되지 않은 5 % fallback"으로 표시합니다.
- **가드레일 4종** (display sRGB 기준, 수치 5개)

| 가드레일 | 상수 | 임계값 |
|---|---|---|
| ① 휘도 변화 | `MAX_LUMA_P95` | \|ΔY\| p95 ≤ **0.14** (약 36/255) |
| ② 채널 변화 | `MAX_RGB_P95` | 픽셀별 max\|ΔRGB\| p95 ≤ **0.24** |
| ③ 채도 증가 | `MAX_CHROMA_GAIN_P95` | (max − min) 증가량 p95 ≤ **0.22** |
| ④ 신규 클리핑 / 크러시 | `MAX_ADDITIONAL_CLIP` | 원본 < 0.98 → 결과 ≥ 0.995 인 비율 ≤ **0.01** |
| | `MAX_ADDITIONAL_CRUSH` | 원본 휘도 > 0.035 → 결과 < 0.015 인 비율 ≤ **0.01** |

- GUI 초기 강도는 "잠정 50 %"이고, 분석은 Creative(또는 덮어쓴) LUT에만 제공합니다.

### 3.2 canon-pf3-studio

#### `studio/` — 대화형 편집기 **[코드/문서]**

- **LUT 레이어 스택**: `.cube` / Hald, 순서 변경, 불투명도 조절. LUT만 바꿀 때는 Canon 현상 캐시를 재사용합니다.
- **DPP 네이티브 RAW 파라미터** ([`canon_dpp_worker._apply_settings`](../studio/canon_dpp_worker.py#L206))

| 파라미터 | 속성 ID |
|---|---|
| 노출 | `0x20001` |
| WB 모드 / Kelvin | `0x20101` / `0x20102` |
| WB Shift A-B / G-M | `0x20106` / `0x20105` |
| 출력 sRGB | `0x10200` |
| 스타일 | `0x20301` |
| Contrast / Color Tone / Saturation | `0x20303` / `0x20304` / `0x20305` |
| Sharpness (강도 / 세밀도 / 임계값) | `0x20308`–`0x2030A` |

- **Creative 컨트롤** ([`creative_controls.py`](../studio/creative_controls.py))
  - 5점 단조 톤커브 (x = 0, .25, .5, .75, 1)
  - 6축 HSL (Red 29° / Yellow 90° / Green 142° / Cyan 195° / Blue 264° / Magenta 330°, OKLab 기반)
  - Color Chrome / Blue Chrome 스타일 농도
  - Recipe Highlight / Shadow (−2…+4), Recipe Color (−4…+4), Recipe WB (R/B ±9)
  - Recipe WB와 Recipe Color는 **사용자 LUT 앞에**, 나머지는 **뒤에** 구워 넣습니다.
- **분석·비교 도구**: Scopes (Histogram / RGB Parade / Vectorscope), Undo/Redo, **스냅샷 A/B/C**
- **프로젝트 저장**: `.canonstyleproject` 휴대용 ZIP. LUT를 포함하고 SHA-256 검증·경로 안전성을 확인합니다. 사진은 포함하지 않습니다.

#### `template/` — 데이터 기반 정밀 재현 **[코드]**

- 입력: 실제 Lightroom 렌더 결과
  - **Hald CLUT**: `HaldCLUT_Identity.png` → 프리셋 적용 → `.tif`. 기준본은 `HaldCLUT_AdobeStandard.tif`.
  - **RAW / TIFF 쌍**: 사용자가 직접 촬영한 Canon RAW 3~4장(`template/<ID>.CR3`)과 그 Adobe Standard 기준본 · 프리셋 적용본
- 학습
  - **T** (Adobe Standard → 타깃): Hald로 학습하고, 사진 쌍으로 LOO 진단을 합니다. RAW 전용 설정(프로필·캘리브레이션)이 크게 빗나가면 `--with-photos` 를 씁니다.
  - **M** (Canon 베이스 렌더 → Adobe Standard): 사진 4쌍으로 학습한 17³ 정규화 LUT
  - **G = T ∘ M**, λ는 leave-one-out ΔE2000 으로 선택
- 노이즈 통제 규칙: 렌즈교정·샤프닝·색수차·색노이즈를 0으로 내보내도록 요구하고 `validate_tiffs.py` 로 검사합니다.

### 3.3 지향점의 차이

| 관점 | PB | canon-pf3-studio |
|---|---|---|
| 철학 | 범용 · 즉시 변환. 근사를 허용하되 한계를 명시 | 정밀 재현. 데이터 준비 비용을 감수 |
| 현상 프리셋 XMP | 슬라이더를 display-RGB로 근사 | **실제 Lightroom 렌더**(Hald + 사진)로 학습해 근사 문제를 피함 |
| 크리에이티브 프로필 XMP | RGBTable 정확 디코드 | 미지원. 단 `.acr` RGBTable 본문 디코더는 있음 ([`acr_table.py`](../template/_work/scripts/acr_table.py)) |
| 강도 / 안전성 | 가드레일 기반 자동 추천 | 수동 불투명도 + ΔE 리포트 |
| LUT 성격 판별 | 콘텐츠 분류기 | 없음 |
| Lightroom TIFF 쌍 피팅 | v1.1에서 **제거**("cumbersome", CHANGELOG) | 핵심 파이프라인 |

---

## 4. 프리뷰와 렌더링 엔진 비교

| 항목 | PB `canon_render.py` | Studio `canon_dpp_worker.py` (+ `canon_engine.py`) |
|---|---|---|
| 런타임 | PSE에 딸린 DPP4Lib `DppCore.dll` + `icc/NS.ICC` | 같음 (`canon_runtime.discover_pse`) |
| PF3 적용 | **`DppSetPictureStyleFile(recipe, path)` → `0x20301 = 255`** (불러온 파일을 선택. 기본 enum이 아님) | `0x20301 = 기본 스타일 enum` (0x81~0x88). **PF3 파일은 로드하지 않음** |
| 룩 적용 위치 | Canon 현상기 내부 (PF3 편집 속성) | DPP 출력 RGB 위에 Python/Pillow로 LUT 스택 합성 |
| 현상 설정 | Revert → 노출 0, As Shot WB(255), Shift 0, sRGB (`0x20303`–`0x2030A` 는 건드리지 않음) | 노출 / WB / Kelvin / Shift / 스타일 / Contrast / Tone / Sat / Sharp 전부 노출 |
| 프로세스 모델 | 요청마다 자식 프로세스 (`--canon-render-worker`, 타임아웃 90 s, `CREATE_NO_WINDOW`) | 상주 워커 + JSON-lines stdin/stdout IPC (`render` / `ping` / `close_raw` / `shutdown`) |
| 첫 프레임 | **한 번 렌더해서 버림** (색 불안정 회피) | 같은 이유로 ≤ 480 px **워밍업 1회** (2·3번째 프레임이 바이트 단위로 같음을 확인했다는 주석) |
| 해상도 | **1620×1080 / 1080×1620 고정**, 3:2(비율 1.45–1.55)만 허용 | 기본 1620×1080. 세로는 1080×1620 초과를 거부. 가로 줌은 고해상도 허용 |
| 경로 API | `DppCreateFileStream` (wchar) | `DppCreateFileStreamA` (mbcs) |
| 오차 리포트 | 베이스 PF3(identity 피팅) 렌더에 목표 LUT를 적용한 결과와 PF3 실제 렌더를 비교: `native_rgb_mae_255`, p95 | 없음 (ΔE 리포트는 템플릿 오프라인 단계에서만) |
| 프리뷰 모드 | "캐논 PF3 실제 현상" / "고해상도 LUT 목표 참고" | "Working Preview" / "Canon 33³ LUT Preview" (스택을 33³로 양자화해 시뮬레이션, [`quantized_stack_lut`](../studio/canon_engine.py#L964)) |

**함의**

- Studio의 Canon 33³ Preview는 **테이블 양자화 효과**는 정확히 보여 줍니다.
- 그러나 다음 두 가정을 전제로 합니다 **[코드 주석: "the base PF3 table must NOT be applied a second time"]**.
  1. DPP의 기본 enum 렌더가 베이스 PF3 테이블과 같다.
  2. 테이블이 실제 소비자(DPP4 / 카메라)에서 그대로 쓰인다.
- PB의 "실제 현상" 모드는 **PF3 파일 자체를 Canon이 어떻게 해석하는지** 보여 줍니다. 이 저장소에는 이 관점이 없으며, 이것이 P0의 출발점입니다.

---

## 5. GUI · 다국어 · 배포 · 테스트 체계 비교

| 항목 | Picture Bridge v1.1 | canon-pf3-studio |
|---|---|---|
| GUI 툴킷 | Tkinter (`app.py` 715줄). 1.가져오기 / 2.색 변환 설정 / 3.파일 생성 3단 구성 | PySide6 ([`canon_style_studio.py`](../studio/canon_style_studio.py) 1,780줄). 커스텀 위젯 (ToneCurve, Scope, Snapshot) |
| 다국어 | **한국어(기본) / English / 日本語 / 简体中文**. 재시작 없이 전환, `%APPDATA%\PictureBridge\settings.json` 에 저장, `PICTURE_BRIDGE_CONFIG_DIR` 로 재정의 | **영문 UI만** (문자열 하드코딩). 저장소 문서는 한국어 |
| 설정·데이터 | 사용자 프로필 폴더 | **포터블**: 실행 파일 옆 `app_data/`, `exported_styles/` |
| 배포 | **소스 ZIP** + `launch_windows.bat`. `build_windows.bat` / GitHub workflow로 `PictureBridge.exe` 빌드 가능(v1.1 배포물에는 EXE 없음) | Studio: [`build_standalone.py`](../studio/build_standalone.py) (PyInstaller, `CanonStyleStudio.exe` onedir + `canon_dpp_worker.exe` onefile), [`package_public_alpha.py`](../studio/package_public_alpha.py). 저장소: [`setup.ps1`](../setup.ps1) (가상환경 · 로컬 Canon 소프트웨어 · 입력 준비 상태 점검), 사진 · 기준 TIFF 는 사용자가 직접 준비 |
| Canon 자산 | 재배포하지 않음 (DLL / ICC / PF3) | 재배포하지 않음. 템플릿 베이스 PF3 는 사용자 PC 의 `EdsCFParse.dll` 로 생성하거나 사용자가 PSE 에서 저장 |
| 테스트 | `unittest discover -s tests` (v0.5 28개, v0.6 40개 [Linux/Xvfb]). 네이티브 테스트는 `CLB_NATIVE_RAW` / `LUT` / `DLL` 환경변수로 선택 실행 **[문서]** | Studio: `SELF_TEST.py`, `REGRESSION_TESTS.py`, `PUBLIC_ALPHA_REGRESSION.py`, `UI_SMOKE_TEST.py`, `PF3_UI_EXPORT_TEST.py`. 템플릿: 단계마다 무결성 검사 (`all_checks_pass`, `check_pf3`, `validate_for_camera`, `pack_manifest.json`) |
| 진단 / 보고 | 피팅·현상 오차 JSON | Studio "Create Test Report" (개인정보 비식별 ZIP), 템플릿 `reports/*.json` |
| 원자적 저장 | 모든 출력 (`.partial` → `os.replace`) | 프로젝트 ZIP, 워커 IPC 출력. PF3는 DLL이 직접 씀 |

---

## 6. canon-pf3-studio 발전을 위한 우선순위별 제언

> **📌 확정 제품 방침 적용 안내 (2026-12-09)**
>
> 이 장의 P0–P3 는 분석 시점의 기술 제언이며, 실제 채택 여부는 [`docs/product-direction.md`](product-direction.md) 의 확정 방침을 따릅니다.
> - **단일 미션**: Canon 공식 픽처 스타일로는 불가능한 톤을 **33³ 12-bit LUT PF3(434,511 B)** 로 구현해 **실제 카메라에 넣는 것**에만 집중합니다.
> - **Track A**: 일반 사용자용 단일 EXE — PF3 **선택 · 확인 · 등록 전용**. 호환성 자동 검사(읽기 전용) + 로컬 캐시(카메라 모델 · 펌웨어 · EOS Utility 버전). 편집 기능 없음.
> - **Track B**: AI 에이전트 사용자용 제작 환경 — `AGENTS.md`(단일 진입 문서) / `SKILL.md` 체계. EXE 릴리즈와 분리 배포.
> - **Non-goals**: 사진 촬영 기능 일절 금지 · GUI 색감 편집 앱 미추가(`studio/` 는 레거시 / 참고 보관) · 범용 포맷 변환 / 타 브랜드(LUMIX 등) / DPP 호환용 근사 타협 제외.
>
> 각 제언 제목 아래의 **상태 배지**와 "방침 적용" 상자가 이 문서와 제품 방침 사이의 기준입니다. 본문의 기술 내용은 기록 보존을 위해 그대로 두었으며,
> 상태 배지와 본문이 다르게 읽히면 **상태 배지가 우선**합니다. 7장 모듈 대응표의 P0–P3 표기도 같은 기준으로 읽습니다.

### 6.0 제품 방침 기준 정렬 요약

| 구분 | 제언 (원래 우선순위) | 상태 | 방침 기준 범위 · 이유 |
|---|---|---|---|
| **채택 — Track A** | P0 의 "미검증 기종은 읽기 전용 관찰 먼저" · 버전 / 펌웨어 기록 원칙 | `[Track A 일부 반영]` | Track A 호환성 자동 검사(읽기 전용) · fail-closed · 캐시 키(모델 · 펌웨어 · EOS Utility 버전)의 근거 |
| **채택 — Track A** | P2 i18n 중 "사용자 언어로 된 UI" 원칙 | `[Track A 일부 반영]` | 신규 EXE 앱은 쉬운 한국어 안내가 기본. `studio/` 의 i18n 작업은 비채택 |
| **채택 — Track B** | P2 하드코딩 로컬 경로 정리 (템플릿 스크립트 · `SKILL.md`) | `[Track B 채택 — 최우선]` | 타 사용자 에이전트가 자립 실행하기 위한 필수 조건 (방침 로드맵 B1) |
| **채택 — Track B** | P0 DPP4Lib 실로드 렌더 도구 (`dpp_pf3_render.py`) | `[Track B 부분 채택 — 진단 한정]` | "카메라 전용 산출물의 알려진 한계"를 기록하는 진단용. 결과와 무관하게 33³ 규격은 바꾸지 않음 |
| **채택 — Track B** | P2 LUT 이상 징후 · 가드레일 지표의 제작 리포트 기록 | `[Track B 부분 채택 — 리포트 한정]` | 템플릿 제작 품질 점검용 리포트만. `studio/` UI 기능은 비채택 |
| **채택 — Track B** | P1 XMP 크리에이티브 프로필 **임포트** | `[Track B 부분 채택 — 임포트 한정 · 후순위]` | PF3 제작 재료 입력 확장이므로 미션 안. **익스포트는 비채택** |
| **의도적 비채택** | P0 의 Studio 워커 · "PF3 Verify" 프리뷰 모드, F2–F4 실험군, 카메라 촬영 측정 단계(3단계) | `[비채택 — 제품 방침 제외]` | 편집 GUI 신규 기능 금지 · DPP 호환 근사 판별 불필요 · 사진 촬영 유도 / 기능 금지 |
| **의도적 비채택** | P1 XMP 프로필 **익스포트** (Canon 룩 → Lightroom 프로필) | `[비채택 — 제품 방침 제외]` | 범용 포맷 변환 |
| **의도적 비채택** | P1 33³ sRGB `.cube` / LUMIX `.cube` 내보내기 | `[비채택 — 제품 방침 제외]` | 범용 변환 · 타 브랜드 출력 |
| **의도적 비채택** | P2 Studio LUT 배지 · Auto opacity 버튼, Studio i18n | `[비채택 — 제품 방침 제외]` | `studio/` 는 레거시 / 참고 보관, 편집 GUI 기능 추가 금지 |
| **의도적 비채택** | P3 하이브리드 PF3 (33³ + 다항식 편집 속성) · DPP 용 분리 산출물 | `[비채택 — 제품 방침 제외]` | DPP 호환을 위한 근사 타협. 산출물은 카메라용 33³ 단일 규격 |

> 경로는 모두 이 저장소 루트 기준입니다.
> 공통 제약: `camera-register/` 와 `studio/camera_install/` 은 원본 보존 대상이므로 수정하지 않습니다.
> `studio/` 를 수정하면 `template/_work/vendor/` 사본(`canon_engine.py`, `canon_dpp_worker.py` 등)과의 동기화 정책도 함께 정해야 합니다.

### P0 (최우선) — 생성 PF3의 DPP4 실로드 검증 도구 + 교차 리스크 실증 실험

**상태**: `[Track B 부분 채택 — 진단 한정]` `[Track A 일부 반영]` `[일부 비채택 — 제품 방침 제외]`

> **방침 적용** ([제품 방침 §4 · §5](product-direction.md))
> - **채택 (Track B, 진단 한정)**: `dpp_pf3_render.py` 와 `dpp.py` 훅 재사용, F0 / F1 의 DPP4Lib · DPP4 앱 측정(아래 측정 1 · 2단계).
>   목적은 "카메라용 33³ PF3 가 PC 현상 소프트웨어에서 다르게 보일 수 있는지"를 **알려진 한계로 기록**하는 것뿐입니다. 결과가 어떻게 나와도 산출물 규격(33³ · 434,511 B)은 바꾸지 않습니다.
> - **Track A 반영**: "미검증 바디는 읽기 전용 관찰 모드를 먼저" 원칙과 버전 · 펌웨어 기록 항목은 Track A 의 호환성 자동 검사 · fail-closed · 캐시 키(카메라 모델 · 펌웨어 · EOS Utility 버전)의 근거가 됩니다.
> - **비채택**: `studio/canon_dpp_worker.py` · `studio/canon_style_studio.py` 변경("PF3 Verify" 프리뷰 모드 — 편집 GUI 신규 기능 금지),
>   F2 · F3(DPP 호환 근사 · 하이브리드 판별용 — P3 비채택으로 불필요), F4(Studio 생성 베이스 — `studio/` 레거시, 참고 기록만),
>   판정 매트릭스 "후속" 열의 DPP 용 별도 산출물 · 하이브리드.
> - **사진 촬영 관련**: 아래 측정 3단계(카메라 촬영 비교)는 **수행 계획에서 제외**합니다. 어떤 앱 · 스크립트도 셔터 제어나 자동 테스트 샷을 하지 않으며,
>   실기 색 확인이 필요하면 사람이 카메라를 직접 조작합니다.

**배경**

- 2.5절의 가설 (a)·(b)가 맞다면, 현재 산출물은 카메라에서는 맞지만 DPP4 RAW 현상에서는 룩이 사라질 수 있습니다.
- Studio에서 생성 베이스로 내보낸 PF3는 DPP4에서 비정상 렌더가 될 수도 있습니다.
- 현재의 무결성 검사(크기·헤더·라운드트립·단조성)는 모두 **바이트 수준**이라서 이 문제를 잡지 못합니다. PB가 v0.5에서 얻은 교훈과 같습니다.

**적용 대상 파일**

| 파일 | 변경 내용 | 방침 |
|---|---|---|
| 새 스크립트 `template/_work/scripts/dpp_pf3_render.py` (또는 [`check_pf3.py`](../template/_work/scripts/check_pf3.py)에 `--render RAW` 옵션 추가) | 아래 구현 흐름 참고 | Track B 채택 (진단 한정) |
| [`template/_work/scripts/dpp.py`](../template/_work/scripts/dpp.py) | 이미 `DppSetPictureStyleFile` 을 바인딩하고 설정 직후 `hook` 을 호출하는 구조가 있으므로 재사용합니다. 훅에서 `SetPictureStyleFile(recipe, pf3)` 와 `_set_u32(0x20301, 255)` 를 실행합니다 | Track B 채택 (진단 한정) |
| [`studio/canon_dpp_worker.py`](../studio/canon_dpp_worker.py) | `settings["pf3_path"]` 가 있으면 enum 대신 파일을 로드하는 분기를 추가합니다(IPC `render` 명령 확장) | 비채택 (`studio/` 레거시) |
| [`studio/canon_style_studio.py`](../studio/canon_style_studio.py) | 세 번째 프리뷰 모드 **"PF3 Verify (Canon decode)"** 를 추가합니다. 내보낸 PF3를 실제로 로드해 렌더하고, Canon 33³ Preview와의 차이 맵을 보여 줍니다 | 비채택 (편집 GUI 신규 기능 금지) |

`dpp_pf3_render.py` 의 구현 흐름:

1. 같은 RAW를 ① 베이스 PF3(`common.resolve_base_pf3()`)와 ② 생성 PF3로 각각 DPP4Lib에서 현상합니다(1620×1080, 워밍업 포함).
2. ③ **목표** = ①의 렌더에 G를 적용한 이미지(Python)를 만듭니다.
3. ②와 ③을 비교해 ΔE2000 mean / p95 와 RGB MAE / p95 를 계산합니다.
4. ②와 ① 사이의 차이가 거의 0이면 **"테이블 무시"로 판정**합니다.
5. 결과를 `reports/dpp_pf3_verify.json` 에 기록합니다.

**교차 리스크 실증 실험 프로토콜 (제안)**

| 파일 | 구성 | 목적 | 방침 |
|---|---|---|---|
| F0 | 베이스 PF3 그대로 | 대조군 | Track B 진단 채택 |
| F1 | 현재 방식의 LUT PF3. **프로브 룩**(강한 상수 색조 이동, 예: 마젠타 +30 / 255)을 테이블에만 씀 | 가설 (a) | Track B 진단 채택 |
| F2 | PB 방식: identity 테이블 + 같은 프로브를 19항 다항식 / `0x40001065` 로 피팅 | 가설 (b) | 비채택 (DPP 호환 근사) |
| F3 | 하이브리드: F1의 테이블 + F2의 편집 속성 | 이중 적용 여부 (P3) | 비채택 (P3 비채택) |
| F4 | Studio 생성 identity 베이스 (편집 속성 0) | 0-map 위험 | 비채택 (`studio/` 레거시, 참고 기록만) |

- 프로브 룩을 쓰는 이유: 효과가 커서 "적용됨 / 무시됨 / 이중 적용"이 ΔE로 확실히 구분됩니다.
- 모든 파일은 [`check_pf3.py`](../template/_work/scripts/check_pf3.py)를 통과해야 합니다. F2·F3의 크기는 스키마상 434,511 B가 되어야 하지만 실험할 때 확인합니다.

측정 단계:

1. **DPP4Lib**: 템플릿 기준 RAW(`template/<ID>.CR3`)를 F0–F4로 현상하고 위 지표를 계산합니다.
2. **DPP4 데스크톱 앱**: 같은 RAW에 F0–F4를 적용하고, 노출 0 / As Shot WB 조건에서 16-bit sRGB TIFF로 내보내 같은 지표를 계산합니다. 1단계와의 일치 여부로 **DPP4Lib가 데스크톱 앱을 대리할 수 있는지** 확인합니다.
3. **카메라** — *[비채택 — 제품 방침 제외] 이 단계는 촬영 비교를 전제로 하므로 수행 계획에서 제외합니다. 아래는 분석 시점의 원 제안 기록입니다.*
   검증된 흐름으로 F0–F3를 User Def. 1–3에 등록합니다.
   - R7: `camera-register/`
   - RP / R8: Studio Send to Camera
   - 고정 노출·WB, 컬러 차트 장면에서 RAW+JPEG를 촬영합니다.
   - JPEG를 (i) F0 JPEG, (ii) 목표(F0 JPEG에 프로브 적용)와 비교합니다.

판정 매트릭스:

| 관찰 | 결론 | 후속 |
|---|---|---|
| F1: 카메라 O / DPP × | 가설 (a) 확정 | DPP용 별도 산출물 또는 P3 하이브리드 |
| F2: DPP O / 카메라 × | 가설 (b) 확정 | 카메라용은 현재 방식 유지 |
| F3: 어느 한쪽에서 효과 ≈ 2× | 이중 적용 | 단일 하이브리드 금지, 용도별 분리 |
| F4: DPP 비정상 | 0-map 위험 확정 | 생성 베이스에 중립 행렬·커브 기본값 채우기 |

> **방침 정렬**: 위 "후속" 열의 DPP 용 별도 산출물 · P3 하이브리드 · 용도별 분리는 **비채택**입니다.
> 진단 결과(F0 / F1)가 어떻게 나오든 산출물은 카메라용 33³ LUT PF3 단일 규격을 유지하고, DPP 측 결과는 "PC 현상 소프트웨어에서는 같은 색이 보장되지 않음"이라는 **알려진 한계 안내**로만 반영합니다.

기록할 항목:
- DPP4 / PSE / EOS Utility 버전, `EdsCFParse.dll` / `DppCore.dll` 버전 (Studio 워커 `ping` 응답에 이미 있음)
- 바디 펌웨어
- 각 PF3의 SHA-256

**기대 효과**: "바이트상 올바름"에서 "**소비자별 색 정합 검증**"으로 품질 게이트가 올라갑니다. P1–P3의 설계 근거(단일 파일이냐 분리냐)도 실측으로 확정됩니다.
*(방침 정렬: 단일 파일 / 분리 여부는 제품 방침으로 이미 "카메라용 33³ 단일 규격"으로 확정되었으므로, 이 실측은 알려진 한계 기록 용도로만 씁니다.)*

**구현 시 주의사항**

- DPP4Lib 호출은 **반드시 별도 프로세스**에서 합니다(`dpp.py` docstring: "DPP4Lib may crash on bad inputs").
- PB의 호출 순서를 그대로 재현합니다: `RevertRecipe` → 기본 설정 → `SetPictureStyleUserProfile` → `SetPictureStyleFile` → `0x20301 = 255`.
  현재 `DppCore._render_once` 는 `_apply_settings` 뒤에 프로파일을 설정하므로 순서 의존성을 따로 확인합니다.
  PF3 로드 모드에서는 `0x20303`–`0x2030A` 를 건드리지 않는 PB 방식을 기본으로 합니다.
- `dpp.py` 의 `SetPictureStyleFile` 은 argtypes가 `[P, P]` 입니다. PB는 `c_wchar_p` 로 넘기므로 와이드 문자열 포인터로 맞춥니다. 비 ASCII 경로는 PB처럼 ASCII 임시 경로로 복사해서 우회하는 방식이 안전합니다.
- 워밍업 프레임 폐기와 1080×1620 세로 한도 등 기존 워커의 안전장치를 유지합니다.
- 카메라 등록은 문서화된 검증 기종과 흐름으로만 합니다. 미검증 바디는 `camera-register` 의 읽기 전용 관찰 모드를 먼저 거칩니다.

---

### P1 — XMP Creative Profile (RGBTable) 임포트 / 익스포트 브리지

**상태**: `[Track B 부분 채택 — 임포트 한정 · 후순위]` `[익스포트: 비채택 — 제품 방침 제외]`

> **방침 적용** ([제품 방침 §5.3 · 로드맵 B3](product-direction.md))
> - **채택 (Track B, 후순위)**: 크리에이티브 프로필 XMP 를 읽어 **T** 로 쓰는 템플릿 측 임포트(`xmp_profile.py` 임포트 경로, `build_T.py --from-xmp`). PF3 제작 재료의 입력 확장이므로 미션 범위 안입니다.
> - **비채택**: XMP **익스포트**(Canon 룩 → Lightroom 프로필 배포)는 범용 포맷 변환이므로 제외합니다. `studio/canon_engine.py` 변경도 `studio/` 레거시 방침에 따라 제외합니다.

**배경**

- Adobe 크리에이티브 프로필은 실제 3D LUT(`crs:RGBTable`)를 담고 있어서 **손실 없이 디코드**할 수 있습니다.
- 분석 시점의 템플릿은 이런 프로필도 Lightroom에서 Hald와 사진 TIFF를 내보내야만 쓸 수 있었습니다(이후 `build_T.py --from-xmp` 로 직접 임포트 지원).
- [`acr_table.py`](../template/_work/scripts/acr_table.py)에는 이미 RGBTable **본문** 디코더(`nominal + delta & 0xFFFF`, primaries / gamma 메타데이터)가 있으므로, **XMP base85 래퍼 계층만 없는 상태**입니다.

**적용 대상 파일**

| 파일 | 변경 내용 | 방침 |
|---|---|---|
| 새 모듈 `template/_work/scripts/xmp_profile.py` | 아래 임포트 / 익스포트 흐름 참고 | 임포트만 Track B 채택 (후순위) |
| `template/_work/scripts/build_T.py` | `--from-xmp PROFILE.xmp` 옵션 추가 (Hald 단계 생략) | Track B 채택 (후순위) |
| `studio/canon_engine.py` | `parse_lut_file` 에서 `.xmp` 크리에이티브 프로필을 LUT 레이어로 받기. 최종 스택을 32³ XMP로 내보내는 기능 추가 | 비채택 (`studio/` 레거시 · 범용 변환) |

`xmp_profile.py` 의 흐름:

- **임포트**: XMP → base85 → zlib → `acr_table` 과 같은 본문 파서 → 선언 색공간을 sRGB 33³로 변환 → `cache/G_T33.npy` 형식의 **T**로 저장
- **익스포트**: T → 32³ RGBTable → XMP *(비채택 — 범용 포맷 변환)*

**기대 효과**

- 크리에이티브 프로필은 Lightroom 내보내기 없이 바로 PF3 제작에 쓸 수 있습니다(T 자리에 들어가고, M은 기존 것을 재사용).
- 반대 방향으로 Canon 룩을 Lightroom 프로필로 배포할 수 있습니다. *(비채택 — 제품 방침 제외)*

**구현 시 주의사항**

- **정의역을 지켜야 합니다.**
  - G = T ∘ M 의 입력은 "Canon 베이스 렌더"이고, T의 입력은 "Adobe Standard 렌더"입니다.
  - **XMP 익스포트에는 G가 아니라 T를 써야** Lightroom에서 의미가 맞습니다.
  - 임포트한 프로필 테이블도 T로 취급하고 M과 합성해야 합니다.
- **현상 프리셋 XMP**(슬라이더)는 PB도 근사라고 인정하는 영역이므로 기존 **Lightroom Hald / TIFF 파이프라인을 유지**합니다.
  `validate_tiffs.py` 가 이미 `crs:RGBTable` 존재를 감지하므로, 그 결과를 이용해 경로를 자동으로 안내하면 됩니다.
- 보안 한도(16 MiB XML, 압축 해제 8 MiB, DOCTYPE / ENTITY 거부, 선언 크기 대조)를 PB 수준 이상으로 둡니다.
- RGBTable 그리드는 **최대 32³** 이므로 33³ → 32³ 리샘플 오차를 리포트합니다.
- 프로필의 Amount 범위(min / max amount)와 다른 프로필 단계(베이스 프로필 참조)는 재현되지 않는다고 경고합니다.
- Lightroom에서 실제로 가져오기 되는지는 PB도 확인하지 않았으므로, 직접 수동으로 검증하는 단계를 둡니다.

---

### P1 — 33³ sRGB `.cube` 및 LUMIX `#LUMIXPHOTOSTYLE` `.cube` 내보내기

**상태**: `[비채택 — 제품 방침 제외]`

> **방침 적용** ([제품 방침 §5.3](product-direction.md)): Photoshop 용 일반 `.cube` 와 LUMIX 등 타 브랜드 출력은 "33³ 톤을 Canon 카메라에 넣는다"는 단일 미션 밖의
> **범용 변환 / 타 브랜드 지원**이므로 추가하지 않습니다. 아래 본문은 분석 시점의 원 제언을 기록용으로만 보존합니다.

**배경**

- 지금은 PF3 외의 출력이 없어서 같은 룩을 Photoshop이나 다른 카메라로 재사용할 수 없습니다.
- PB는 Photoshop용 33³ CUBE와 LUMIX CUBE의 RGB 행을 **바이트 단위로 같게** 만들고, 헤더 태그만 다르게 둡니다.

**적용 대상 파일**

| 파일 | 변경 내용 | 방침 |
|---|---|---|
| [`template/_work/scripts/pack.py`](../template/_work/scripts/pack.py) | `--cube` 와 `--lumix-style STD` 옵션을 추가해 팩에 `03_<NAME>_sRGB.cube` 등을 포함 | 비채택 |
| `studio/canon_engine.py` / `studio/canon_style_studio.py` | 최종 효과 스택 내보내기 추가. `quantized_stack_lut` 과 같은 콜백으로 33³를 샘플링 | 비채택 |

**기대 효과** *(원 제언 기록 — 비채택)*: 한 번 만든 룩을 PF3, Photoshop, LUMIX로 재사용할 수 있고, 팩의 활용도가 높아집니다.

**구현 시 주의사항**

- **인덱스 순서**: 이 저장소의 배열은 `[r, g, b]`(B가 가장 빠름)이지만 CUBE 표준은 **R이 가장 빠릅니다**. `for b: for g: for r:` 순서로 쓰거나 축을 전치합니다.
- PB 규칙을 따릅니다.
  - `TITLE` 은 ASCII로 정제하고 따옴표·개행 주입을 막습니다(최대 64자).
  - `DOMAIN_*` 은 생략합니다(카메라 파서 호환).
  - 소수 9자리, [0, 1] clip, 클리핑 비율을 리포트합니다.
  - `.partial` 로 쓰고 구조 재검증을 통과한 뒤 `os.replace` 합니다.
- **정의역 경고를 반드시 남깁니다.**
  - G는 Canon 베이스 렌더 위의 변환이고, T는 Adobe Standard 렌더 위의 변환입니다.
  - LUMIX `STD` 태그는 베이스 Photo Style만 지정할 뿐 색공간 변환이 아닙니다.
  - 따라서 LUMIX 출력은 "실험적 · 실기 검증 필요"로 표시합니다.

---

### P2 — 콘텐츠 기반 LUT 분류기 + RAW 1–5장 안전 강도 가드레일

**상태**: `[Track B 부분 채택 — 리포트 한정]` `[Studio UI: 비채택 — 제품 방침 제외]`

> **방침 적용** ([제품 방침 §5.2 · 로드맵 B3](product-direction.md))
> - **채택 (Track B, 선택)**: 템플릿 `build_lut.py` 가 최종 G 의 분류 결과와 가드레일 지표를 리포트(`lut_build.json`)에 기록해 제작 이상 징후를 감시하는 용도. 산출물 규격은 바꾸지 않습니다.
> - **비채택**: `studio/` 의 LUT 레이어 배지 · "Auto opacity" 버튼 등 편집 GUI 기능(편집 앱 신규 기능 금지, `studio/` 레거시).
> - 참고: 가드레일 분석용 RAW 는 기존에 보유한 RAW 파일을 쓰며, 분석을 위해 새로 촬영하도록 유도하지 않습니다.

**배경**

- Studio LUT 스택에 Log / 기술용 LUT가 섞여 들어오면, 불투명도를 낮추는 것으로는 고칠 수 없는 색공간 불일치가 생깁니다.
- 불투명도는 지금 사람이 감으로 정합니다.

**적용 대상 파일**

| 파일 | 변경 내용 | 방침 |
|---|---|---|
| 새 모듈 `studio/lut_analysis.py` | 분류기 + 가드레일 | 비채택 (`studio/` 레거시). 분석 로직은 Track B 템플릿 측에 둠 |
| `studio/canon_style_studio.py` | LUT 레이어 배지 (Creative / Technical / Hybrid / Uncertain + 수동 덮어쓰기), "Auto opacity · 1–5 RAW" 버튼 | 비채택 (편집 GUI 신규 기능 금지) |
| (선택) `template/_work/scripts/build_lut.py` | 최종 G의 분류 결과와 가드레일 지표를 `lut_build.json` 에 기록해 이상 징후를 감시 | Track B 채택 (리포트 한정) |

**기대 효과**: 잘못된 LUT 사용을 미리 경고할 수 있고, 재현 가능한 안전 강도를 출발점으로 쓸 수 있습니다.

**구현 시 주의사항**

- PB의 임계값(3.1절)을 그대로 가져오되, **분석용 베이스 렌더는 rawpy가 아니라 DPP4Lib Canon 렌더**를 씁니다. 이 저장소의 LUT 정의역이 Canon 렌더이기 때문이며, 이미 상주 워커가 있습니다.
- 분류는 **휴리스틱**입니다. 내보내기를 막지 않고, 강도 추천의 적용 가능 여부만 바꿉니다.
- 5 % fallback은 "검증되지 않은 값"으로 명확히 표시합니다.
- 가드레일은 화질의 "안전성" 지표이지 미적 최적값이 아니라는 점을 UI 문구에 밝힙니다.

---

### P2 — `studio/` 한국어 / 영어 i18n + 하드코딩 로컬 경로 정리

**상태**: `[경로 정리: Track B 채택 — 최우선]` `[i18n: Track A 일부 반영 / studio 적용은 비채택]`

> **방침 적용** ([제품 방침 §3.3 · §4.2 · 로드맵 B1](product-direction.md))
> - **채택 (Track B, 최우선)**: 템플릿 스크립트(`common.py` · `validate_for_camera.py` · `lcp.py`)와 `SKILL.md` 의 하드코딩 경로를 저장소 상대경로 · 환경변수 · 자동 탐색으로 정리.
>   타 사용자 에이전트가 자립 실행하기 위한 필수 조건입니다. `camera-register/` 는 등록 로직을 그대로 두고 실행 경로만 저장소 상대경로로 통일하며, `studio/camera_install/` 은 수정하지 않습니다.
> - **Track A 반영**: "사용자 언어로 된 쉬운 UI" 원칙은 신규 EXE 앱의 기본 요건(쉬운 한국어 안내)으로 반영합니다.
> - **비채택**: `studio/i18n.py` · `studio/canon_style_studio.py` · `studio/project_state.py` 의 i18n 작업(`studio/` 레거시, 편집 GUI 개선 대상 아님).

**배경**

- Studio UI는 영문 하드코딩이라 한국어 사용자의 진입 장벽이 됩니다.
- 분석 시점에는 일부 스크립트와 문서가 고정 경로를 사용했습니다(B1 에서 저장소 상대경로 · 환경변수 · 자동 탐색으로 정리, [`README.md` §3 "경로 규칙"](../README.md) 참고).
  - [`template/_work/scripts/common.py`](../template/_work/scripts/common.py) `PSE_DIR = C:\Program Files\Canon\Picture Style Editor`
  - [`validate_for_camera.py`](../template/_work/scripts/validate_for_camera.py) `TOOL = <원 작업 PC 절대경로>\register_pf3_cli.py` *(B1 에서 상대경로·환경변수로 정리 완료)*
  - [`lcp.py`](../template/_work/scripts/lcp.py) `LCP_DIR`
  - [`SKILL.md`](../skills/canon-pf3-lut-workflow/SKILL.md) 안의 사용자 홈 / 개인 폴더 경로
  - `check_pf3.py` docstring

**적용 대상 파일**

| 파일 | 변경 내용 | 방침 |
|---|---|---|
| 새 모듈 `studio/i18n.py` | `ko` / `en` 카탈로그와 `tr(key)` | 비채택 (`studio/` 레거시) |
| `studio/canon_style_studio.py` | 문자열을 키로 치환 | 비채택 (`studio/` 레거시) |
| `studio/project_state.py` | 언어 설정을 `settings.json` 에 저장 | 비채택 (`studio/` 레거시) |
| `template/_work/scripts/common.py` | `PSE_DIR = os.environ.get("CANON_PSE_DIR")` 를 우선하고, 없으면 `studio/canon_runtime.discover_pse()` 를 재사용해 자동 탐색 | Track B 채택 |
| `template/_work/scripts/validate_for_camera.py` | `TOOL` 을 `ROOT.parent / "camera-register/_scripts/register_pf3_cli.py"` 로 바꾸고 환경변수로 재정의할 수 있게 함 | Track B 채택 |
| `template/_work/scripts/lcp.py` | `LCP_DIR` 환경변수화 | Track B 채택 |
| `skills/canon-pf3-lut-workflow/SKILL.md` | 저장소 상대경로로 갱신 | Track B 채택 |

**기대 효과**

- 새 PC에서 `setup.ps1` 만 실행하면 바로 동작합니다.
- 한국어 사용자의 사용성이 좋아집니다.
- PB처럼 `*_CONFIG_DIR` 류 환경변수로 테스트를 격리할 수 있습니다.

**구현 시 주의사항**

- `camera-register/` 는 등록 로직을 그대로 두고 실행 경로만 저장소 상대경로로 바꿉니다. `studio/camera_install/` 은 수정하지 않습니다.
- Canon 기술값(스타일 ID, 파일 확장자, 속성 ID)은 번역하지 않습니다(PB와 같은 방침).
- i18n 전환이 렌더 캐시를 무효화하지 않아야 합니다.
- 회귀 테스트(`UI_SMOKE_TEST.py`)에 언어 전환 케이스를 추가합니다.
- upstream과의 diff가 커지므로 `UPSTREAM_INFO.md` 의 로컬 수정 목록을 갱신합니다.

---

### P3 — 하이브리드 PF3 (33³ 테이블 + 편집 속성 동시 수록) 호환성 실험과 배포 정책 확정

**상태**: `[비채택 — 제품 방침 제외]`

> **방침 적용** ([제품 방침 §1 · §5.3](product-direction.md)): 하이브리드 PF3 와 DPP 용 분리 산출물(`02_<NAME>_DPP.pf3`)은 **DPP 호환을 위한 다항식 근사 타협**이므로 추가하지 않습니다.
> 배포 정책은 이미 "카메라용 33³ LUT PF3(434,511 B) 단일 규격"으로 확정되었습니다. 편집 속성을 바꾸면 검증된 등록 흐름의 재검증 부담도 생기므로 미션 집중 원칙과도 맞지 않습니다.
> 아래 본문은 분석 시점의 원 제언을 기록용으로만 보존합니다.

**배경**

- P0 결과에 따라 "카메라는 테이블, DPP는 편집 속성"이 확정되면, 한 파일에 둘 다 담는 하이브리드로 **양쪽 소비자를 모두 만족**시킬 수 있습니다.
- 크기 측면: PB 방식이 쓰는 `0x40001021`/`29`/`65` 는 **고정 크기**이고, `0x40001023`/`2B` 는 8 B, `0x40001008` 은 456 B 그대로이므로 **434,511 B 규격을 유지**할 수 있습니다.
  반면 템플릿 `--native` 산출물은 크기가 가변이라 등록 도구 규격 밖입니다.
- 정의역 측면: G는 "Canon 베이스 렌더 위의 변환"이므로, PB의 "베이스 스타일 위에 편집 속성 적용" 모델과 정의역이 맞는다고 볼 수 있습니다 **[가설]**.

**적용 대상 파일**

| 파일 | 변경 내용 |
|---|---|
| `template/_work/scripts/build_pf3.py` | `--hybrid` 옵션: 테이블은 현행대로 두고, G를 19항 다항식 + 12-knot 커브로 피팅해(PB `canon_fit` 알고리즘을 재구현하고 held-out 오차를 리포트) `0x40001021`/`29`/`65` 에 기록 |
| `template/_work/scripts/check_pf3.py` | 하이브리드 여부와 편집 속성 요약을 리포트 |
| (P0 도구) `dpp_pf3_render.py` | 이중 적용 판별 |

**기대 효과** *(원 제언 기록 — 비채택)*: 파일 하나로 카메라와 DPP4 일괄 현상을 모두 지원할 수 있고, 사용자 혼란(DPP에서 룩이 안 보이는 문제)이 사라집니다.
*(방침 정렬: 이 혼란은 Track A 의 "PC 현상 소프트웨어에서는 같은 색이 보장되지 않음" 안내로 다룹니다.)*

**구현 시 주의사항**

- **이중 적용 판별이 먼저입니다.** P0의 F3 결과에 따라 정책을 정합니다.
  - 카메라와 DPP 모두 정상 → **단일 하이브리드 파일**
  - 어느 한쪽에서 이중 적용 → **용도별 분리 배포**: `01_<NAME>_LUT.pf3`(카메라용, 현행) + `02_<NAME>_DPP.pf3`(identity 테이블 + 편집 속성, DPP용)
  - `pack.py` 의 매니페스트에 용도를 명시합니다.
- 등록 도구와 카메라 흐름(R7 / RP / R8)은 지금까지 **PSE 원본 또는 0 값 편집 속성**으로만 검증되었습니다. 편집 속성을 바꾼 하이브리드는 반드시 실기로 재검증합니다.
- 다항식 근사는 국소 색상 변화·비단조 변환에 약하므로(PB 자체 문서), DPP용 결과물에는 held-out 오차와 DPP 실측 ΔE를 함께 리포트합니다.
- `0x40001008` 을 0으로 둘지(PB) 템플릿 원본을 유지할지는 P0 실험에서 함께 판별합니다.

---

## 7. 모듈 대응표 (Reference Mapping)

| Picture Bridge v1.1 | 역할 | canon-pf3-studio 대응 | 비고 |
|---|---|---|---|
| `pf3_native.py` (`SIZES`, `STYLE_IDS`, `NativeSerializer`, `make_properties`, `validate_envelope`, `export_pf3`) | PF3 스키마·직렬화·검증 | [`studio/canon_engine.py`](../studio/canon_engine.py) (`PROPERTY_ORDER`, `PICTURE_STYLE_IDS`, `EdsCFParse`, `generated_pf3_properties`, `validate_pf3_header`, `export_pf3`), [`template/_work/scripts/pf3io.py`](../template/_work/scripts/pf3io.py), [`build_pf3.py`](../template/_work/scripts/build_pf3.py) | 스키마는 같고 기록 대상은 반대 |
| `canon_fit.py` | 19항 다항식 + 12-knot 커브 피팅 | 직접 대응 없음. 유사: [`native_model.py`](../template/_work/scripts/native_model.py) + `build_pf3.py --native` (PSE 편집 공간 피팅) | P3에서 재구현 후보 |
| `canon_render.py` | 생성 PF3를 DPP4Lib에 로드해 현상 | [`studio/canon_dpp_worker.py`](../studio/canon_dpp_worker.py) (enum만), [`template/_work/scripts/dpp.py`](../template/_work/scripts/dpp.py) (`DppSetPictureStyleFile` 바인딩만) | **P0** |
| `xmp_bridge.py` | XMP RGBTable 디코드·인코드, 프리셋 근사 | [`acr_table.py`](../template/_work/scripts/acr_table.py) (`.acr` 본문 디코드), [`build_T.py`](../template/_work/scripts/build_T.py) (Hald 기반 대안), [`validate_tiffs.py`](../template/_work/scripts/validate_tiffs.py) (`crs:RGBTable` 감지) | **P1** |
| `lumix_export.py` | 33³ sRGB / LUMIX CUBE | 없음 | **P1** (`pack.py`, `studio/`) |
| `lut_classifier.py` | 콘텐츠 기반 LUT 분류 | 없음 | **P2** |
| `raw_strength.py` | RAW 1–5장 안전 강도 | 없음 (불투명도 수동) | **P2** |
| `app.py` (Tkinter) | GUI | [`studio/canon_style_studio.py`](../studio/canon_style_studio.py) (PySide6) | |
| `i18n.py`* | 4개 국어 | 없음 | **P2** |
| `lut.py`* | CUBE 로드·샘플링 | `studio/canon_engine.py` (`parse_cube`, `CubeSampler`, `parse_hald_image`), [`lutfit.py`](../template/_work/scripts/lutfit.py) | |
| `photo_loader.py`* (rawpy) | 사진 / RAW 로드 | `studio/canon_engine.py` `decode_canon_raw` (rawpy 폴백) + DPP4Lib 워커 | |
| `cli.py`* | 일괄 변환 CLI | `template/_work/scripts/*` (단계별 CLI) | |
| `tests/`* | 단위·통합 테스트 | `studio/SELF_TEST.py`, `REGRESSION_TESTS.py`, `PUBLIC_ALPHA_REGRESSION.py`, `UI_SMOKE_TEST.py`, `PF3_UI_EXPORT_TEST.py`, 템플릿 무결성 검사 | |
| `build_windows.bat`* | EXE 빌드 | [`studio/build_standalone.py`](../studio/build_standalone.py), [`setup.ps1`](../setup.ps1) | |
| (v1.1에서 제거) Lightroom TIFF 쌍 피팅 | — | [`build_T.py`](../template/_work/scripts/build_T.py) → [`build_lut.py`](../template/_work/scripts/build_lut.py) | 이 저장소의 핵심 |
| (없음) | 카메라 등록 | `camera-register/`, `studio/camera_install/` (Send to Camera) | 이 저장소의 고유 영역 |

\* 분석 사본에 없는 파일이라 PB README / CHANGELOG 기술만 인용했습니다.

---

## 부록 A. 이 문서의 사실 확인 근거

- **속성 크기 합계**: 21개 속성 크기를 더하면 434,281 B입니다. 33³ 테이블은 6 + 33³ × 6 = 215,628 B로 계산됩니다.
- **봉투 헤더**: Picture Style Editor 가 저장한 Standard 베이스 PF3 를 읽기 전용으로 확인했습니다. 크기 434,511 B, 앞 8 B = `0000300050535000`, BE 길이 434,499.
- **코드 대조**: 위 장들에 적은 줄 번호와 파라미터는 작성 시점(2026-12-09) 저장소 HEAD 기준입니다.
- **확인하지 않은 것**
  - DPP4 / 카메라에서의 실제 동작(2.5절 가설): P0로 실험해야 합니다.
  - PB의 Lightroom 가져오기 동작과 PB 산출물의 실제 파일 크기
