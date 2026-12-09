# Better Picture Style

라이트룸 프리셋이나 LUT(`.cube` / `.pf3`)의 색감을 **내 캐논 카메라의 픽처 스타일**로 넣어,
JPEG 촬영 때 바로 그 색감을 쓸 수 있게 해주는 도구입니다.

---

## 나에게 맞는 방법 고르기

| | **Track A — 간편 앱** | **Track B — AI 에이전트 제작** |
|---|---|---|
| 이런 분께 | 이미 `.pf3` / `.cube` 파일이 있고 카메라에 넣기만 하면 되는 분 | 내 라이트룸 프리셋 · 색감을 직접 `.pf3` 로 만들고 싶은 분 |
| 방식 | 앱에서 파일 선택 → 간단 조정 → 카메라 등록 | AI 에이전트가 만들기부터 검증까지 대신 진행 |
| 받을 파일 | `BetterPictureStyle.exe` | `canon-pf3-track-b.zip` |
| 다운로드 | [Track A 릴리스](https://github.com/StopOverthinking/Better-PictureStyle/releases/tag/track-a-v1.0.0) | [Track B 릴리스](https://github.com/StopOverthinking/Better-PictureStyle/releases/tag/track-b-v1.0.0) |

---

## Track A: 간편 앱으로 카메라에 넣기 (Better Picture Style)

**준비물**: Windows 10/11 · Canon EOS Utility 3 · USB 케이블

1. [릴리스 페이지](https://github.com/StopOverthinking/Better-PictureStyle/releases/tag/track-a-v1.0.0)에서 `BetterPictureStyle.exe` 를 받아 실행합니다.
2. `.pf3` 또는 `.cube` 파일을 선택합니다.
3. 강도 · 밝기 · 대비 · 채도를 취향대로 조정하고 호환성 확인을 합니다.
4. 카메라를 USB 로 연결하고 EOS Utility 3 를 연 뒤, 앱의 안내에 따라 등록합니다.

자세한 사용법은 [`app/USER_GUIDE.md`](app/USER_GUIDE.md) 를 참고하세요.

---

## Track B: AI 에이전트로 내 프리셋을 PF3 로 만들기

**준비물**: Windows 10/11 · Canon Picture Style Editor · EOS Utility 3 · AI 에이전트(Claude Code 등) · (선택) Lightroom Classic

1. [릴리스 페이지](https://github.com/StopOverthinking/Better-PictureStyle/releases/tag/track-b-v1.0.0)에서 `canon-pf3-track-b.zip` 을 받아 압축을 풉니다.
2. AI 에이전트에서 압축을 푼 폴더를 열고 "내 프리셋을 PF3 로 만들어줘" 라고 요청합니다.
3. 에이전트 안내에 따라 동봉된 샘플 사진 · 색상표에 프리셋을 입혀 내보내거나, 색감 테이블이 들어 있는 어도비 프로필(`.xmp`) 파일을 전달합니다.
4. 자동으로 만들어진 `.pf3` 를 카메라에 등록합니다. (Track A 앱으로 등록해도 됩니다.)

---

## 자주 묻는 질문 (FAQ)

**어떤 카메라에서 쓸 수 있나요?**
EOS R7 · R50 V 에서 검증되었으며, PF3 픽처 스타일을 지원하는 다른 Canon EOS 카메라도 사용할 수 있습니다. 처음 연결하는 기종은 앱의 호환성 확인(또는 읽기 전용 안전 확인)을 먼저 거친 뒤 등록합니다.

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

이 프로젝트는 Canon Inc. 및 Adobe Inc. 와 관련 없는 독립적인 비공식 오픈소스 프로젝트입니다.
Canon, EOS, Picture Style, Lightroom 등 모든 상표는 각 소유자의 자산입니다.
Canon 소프트웨어(EOS Utility, Picture Style Editor 등)는 사용자가 공식 경로로 별도 설치해 사용합니다.
