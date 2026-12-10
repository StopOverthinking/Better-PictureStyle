# Better Picture Style

마음에 드는 색감을 **내 캐논 카메라의 픽처 스타일**로 넣어, JPEG 촬영 때 바로 쓸 수 있게 해주는 도구입니다.

- **대부분의 분들은 앱 하나(Track A)면 충분합니다.** 받아서 실행하고, 카메라에 넣으면 끝입니다.
- 내 라이트룸 프리셋으로 나만의 색감을 직접 만들고 싶다면 심화 키트(Track B)를 추가로 쓰세요.

---

## Better Picture Style 앱 (Track A · 기본)

함께 배포되는 `.pf3` 파일, 또는 내가 가진 `.pf3` / `.cube` 파일의 **정밀한 색 정보를 손실 없이** 내 캐논 카메라에 적용해 주는 기본 앱입니다.
처음 쓰는 분은 여기서 시작하세요.

**준비물**: Windows 10/11 · Canon EOS Utility 3 · USB 케이블

1. [릴리스 페이지](https://github.com/StopOverthinking/Better-PictureStyle/releases/latest)에서 `BetterPictureStyle.exe` 를 받아 실행합니다.
2. 카메라를 USB 로 연결하고 EOS Utility 3 를 열면, 앱이 자동으로 감지해 호환성 확인을 진행합니다(이미 확인된 카메라는 건너뜁니다).
3. `.pf3` 또는 `.cube` 파일을 선택하고 강도 · 밝기 · 대비 · 채도를 취향대로 조정합니다.
4. 앱의 안내에 따라 카메라의 사용자 설정 1~3 슬롯에 등록합니다.

자세한 사용법은 [`app/USER_GUIDE.md`](app/USER_GUIDE.md) 를 참고하세요.

---

## 기본 제공 픽처 스타일 (`.pf3` 컬렉션)

바로 내려받아 Better Picture Style 앱으로 카메라에 넣을 수 있는 33³ 3D LUT 픽처 스타일 모음입니다.
바이너리 파일은 저장소 용량을 가볍게 유지하기 위해 [전용 릴리스(`pf3-collection`)](https://github.com/StopOverthinking/Better-PictureStyle/releases/tag/pf3-collection)에서 배포합니다.

- **전체 한 번에 받기**: [`BetterPictureStyle_PF3_Collection.zip`](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/BetterPictureStyle_PF3_Collection.zip)
- **릴리스 페이지 · 업데이트 이력**: [`pf3-collection`](https://github.com/StopOverthinking/Better-PictureStyle/releases/tag/pf3-collection) · 폴더 안내: [`pf3/README.md`](pf3/README.md)

| 픽처 스타일 | 파일명 | 바로 받기 |
|---|---|---|
| Aerochrome 16 | `Aerochrome_16_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Aerochrome_16_LUT.pf3) |
| Agfa Ultra 100 | `Agfa Ultra100_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Agfa.Ultra100_LUT.pf3) |
| Agfacolor 40s | `Agfacolor_40s_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Agfacolor_40s_LUT.pf3) |
| Autochrome 50s | `Autochrome_50s_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Autochrome_50s_LUT.pf3) |
| Fuji Superia 800 | `Fuji_Superia_800_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Fuji_Superia_800_LUT.pf3) |
| Ilford Delta 400 | `Ilford Delta 400_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Ilford.Delta.400_LUT.pf3) |
| Ilford FP4 faded | `Ilford_FP4_faded_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Ilford_FP4_faded_LUT.pf3) |
| Kodachrome 70s | `Kodachrome_70s_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Kodachrome_70s_LUT.pf3) |
| Kodak Gold 200 | `Kodak_Gold_200_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Kodak_Gold_200_LUT.pf3) |
| Kodak Ultramax 400 | `Kodak_Ultramax_400_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Kodak_Ultramax_400_LUT.pf3) |
| Polaroid 669 | `Polaroid669_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Polaroid669_LUT.pf3) |
| Portra 400 | `Portra400_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Portra400_LUT.pf3) |
| Technicolor 2 | `Technicolor_2_LUT.pf3` | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Technicolor_2_LUT.pf3) |

---

## 나만의 PF3 직접 만들기 (Track B · 심화)

배포된 `.pf3` 외에, **내가 쓰는 라이트룸 프리셋이나 나만의 고유한 색감**을 직접 `.pf3` 로 만들고 싶을 때 쓰는 AI 에이전트 제작 키트입니다.
만든 `.pf3` 는 위의 Better Picture Style 앱으로 그대로 카메라에 등록합니다.

### 일반 변환기와 무엇이 다른가요?

1. **비슷한 흉내가 아닌 온전한 3D 색감**
   단순한 커브나 수식으로 "비슷하게" 맞추지 않고, 카메라 바디의 정밀한 3D 색감 테이블을 그대로 채웁니다.
   그림자 틴트, 피부톤 보호, 하이라이트 롤오프 같은 필름 특유의 복합적인 색감이 뭉개지지 않고 유지되며, 흑백 · 토닝 필름도 피사체 잔색 없이 의도된 틴트만 정밀하게 재현합니다.

2. **라이트룸과 캐논의 기본 색감 차이까지 실사 보정**
   프리셋 숫자만 그대로 옮기면 캐논 기본 색감과 어긋나기 마련입니다.
   실제 캐논 RAW 와 라이트룸 현상 결과를 대조해, 카메라 JPEG 에서도 라이트룸과 가장 가까운 색이 나오도록 보정합니다.
   `.cube` 파일이 없는 일반 라이트룸 슬라이더 · 커브 프리셋도 그대로 옮길 수 있습니다.

3. **복잡한 진단과 미세 조정은 AI 에이전트가 대신**
   PC 환경 점검, 라이트룸 내보내기 설정 실수 감지, 색 오차 검증은 물론
   "피부톤을 조금만 부드럽게" 같은 반복적인 미세 조정까지 AI 에이전트와 대화로 해결합니다.

**준비물**: Windows 10/11 · Canon Picture Style Editor · EOS Utility 3 · AI 에이전트 앱(Codex · Claude Code · Antigravity 등) · (선택) Lightroom Classic

1. [릴리스 페이지](https://github.com/StopOverthinking/Better-PictureStyle/releases/tag/track-b-v1.1.0)에서 `canon-pf3-track-b.zip` 을 받아 압축을 풉니다.
2. 사용 중인 AI 에이전트 앱(Codex · Claude Code · Antigravity 등)에서 압축을 푼 폴더를 열고 "내 프리셋을 PF3 로 만들어줘" 라고 요청합니다.
3. 에이전트 안내에 따라 동봉된 샘플 사진 · 색상표에 프리셋을 입혀 내보내거나, 색감 테이블이 들어 있는 어도비 프로필(`.xmp`) 파일을 전달합니다.
4. 자동으로 만들어진 `.pf3` 를 Better Picture Style 앱(Track A)으로 카메라에 등록합니다.

---

## 자주 묻는 질문 (FAQ)

**어떤 카메라에서 쓸 수 있나요?**
EOS R7 · R50 V 에서 검증되었으며, 호환성 확인을 통과하는 다른 Canon EOS 카메라에서도 사용할 수 있습니다. 처음 연결하는 기종은 쓰기가 차단된 안전 확인을 먼저 거치며, 미지원 기종은 카메라에 아무것도 기록하지 않고 차단됩니다.

**왜 Canon 프로그램을 따로 설치해야 하나요?**
카메라 연결(EOS Utility 3)과 픽처 스타일 파일 생성(Picture Style Editor)에 각자의 PC 에 설치된 공식 프로그램을 활용합니다.

**Mac 이나 스마트폰에서도 되나요?**
현재는 Windows 10/11 만 지원합니다.

**이미 찍은 사진에도 적용되나요?**
카메라의 픽처 스타일로 등록되므로, 앞으로 그 스타일로 촬영하는 JPEG(및 RAW 미리보기)에 바로 적용됩니다. 이미 찍어둔 사진을 보정하는 도구는 아닙니다.

---

<details>
<summary>개발자 · 고급 사용자 안내</summary>

### 저장소 설정

```powershell
git clone https://github.com/StopOverthinking/Better-PictureStyle.git
cd Better-PictureStyle
powershell -ExecutionPolicy Bypass -File .\setup.ps1            # 전체 환경
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -TrackBOnly # Track B 만
```

### 개발 실행 · 빌드

```powershell
app\.venv\Scripts\python.exe -m app.main                  # Track A 개발 실행
app\.venv\Scripts\python.exe app\build_exe.py             # Track A 단일 EXE 빌드 + 감사
template\_work\.venv\Scripts\python.exe template\_work\scripts\build_track_b_release.py   # Track B ZIP 빌드
```

### 상세 문서

- [`AGENTS.md`](AGENTS.md) — Track B 에이전트 공통 규범
- [`template/README.md`](template/README.md) — PF3 제작 파이프라인 상세
- [`docs/product-direction.md`](docs/product-direction.md) — 제품 방침
- `camera-register/0. 사용법 및 주의사항.txt` — 카메라 등록 도구 안내

</details>

---

## 출처 및 기반 프로젝트 (Credits & Attribution)

이 프로젝트는 **[LvClFER/Lut-to-Canon-Picture-Style](https://github.com/LvClFER/Lut-to-Canon-Picture-Style) (Canon Style Studio, 저작자 `LvClFER`)** 의 코드를 기반으로 일부 기능을 구현했습니다. 원작자께 감사드립니다.

| 구분 | 경로 | 내용 |
|---|---|---|
| 원본 기반 | `studio/` | Canon Style Studio 원본 저장소 스냅샷 (레거시 / 참고 보관, 출처 · 수정 기록: [`studio/NOTICE.md`](studio/NOTICE.md), [`studio/UPSTREAM_INFO.md`](studio/UPSTREAM_INFO.md)) |
| 원본 기반 | `studio/camera_install/` | 원본의 카메라 등록 모듈. Track A 앱이 등록 단계에서 사용하고 EXE 에 함께 번들 |
| 원본 기반 | `template/_work/vendor/` | 원본 엔진 모듈 6개 사본(PF3 직렬화 · DPP4Lib 렌더 등), Track B 가 사용 ([`template/_work/vendor/NOTICE.md`](template/_work/vendor/NOTICE.md)) |
| 독자 개발 | `app/` | Track A 간편 조정 · 등록 앱(Better Picture Style), 호환성 검증 · 로컬 캐시 체계, 단일 EXE 빌드 · 감사 |
| 독자 개발 | `template/_work/scripts/` | Track B 33³ LUT 실사 보정 파이프라인(정합 · T 추정 · LUT 피팅 · PF3 빌드 · 사전 검증 · 패키징) |

- 원본 저장소에는 별도의 오픈소스 `LICENSE` 파일이 명시되어 있지 않습니다. 원본 코드의 권리는 원작자에게 있으며,
  원작자께서 라이선스 조건 지정 · 변경 또는 제거를 요청하시면 즉시 그에 따라 조치하겠습니다.
- 원본 기반 코드의 상세 출처 · 수정 여부와 서드파티 오픈소스 라이선스는 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) 를 참고하세요.

---

이 프로젝트는 Canon Inc. 및 Adobe Inc. 와 관련 없는 독립적인 비공식 오픈소스 프로젝트입니다.
Canon, EOS, Picture Style, Lightroom 등 모든 상표는 각 소유자의 자산입니다.
Canon 소프트웨어(EOS Utility, Picture Style Editor 등)는 사용자가 공식 경로로 별도 설치해 사용합니다.

---

이 프로젝트는 100% 바이브코딩(Vibe Coding)으로 제작되었습니다.
