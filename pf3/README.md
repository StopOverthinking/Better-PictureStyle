# 픽처 스타일 저장소 (`pf3/`)

이 폴더는 Better Picture Style 프로젝트에서 제작 · 관리하는 Canon 33³ 3D LUT 픽처 스타일(`.pf3`) 저장 폴더입니다.

- Git 저장소 용량을 가볍게 유지하기 위해 `.pf3` 바이너리 파일은 Git 이력에 직접 커밋하지 않고(`.gitignore` 제외), 전용 GitHub 릴리스 **[`pf3-collection`](https://github.com/StopOverthinking/Better-PictureStyle/releases/tag/pf3-collection)** 으로 배포합니다.
- 일반 사용자는 아래 링크에서 **전체 묶음 ZIP** 또는 **원하는 스타일 1개**를 바로 다운로드한 뒤, [Better Picture Style 앱](https://github.com/StopOverthinking/Better-PictureStyle/releases/latest)으로 카메라에 등록하면 됩니다.

## 다운로드

- **전체 한 번에 받기**: [`BetterPictureStyle_PF3_Collection.zip`](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/BetterPictureStyle_PF3_Collection.zip)
- **릴리스 페이지**: [`pf3-collection`](https://github.com/StopOverthinking/Better-PictureStyle/releases/tag/pf3-collection)

| 픽처 스타일 | 파일명 | 규격 | 바로 받기 |
|---|---|---|---|
| Aerochrome 16 | `Aerochrome_16_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Aerochrome_16_LUT.pf3) |
| Agfa Ultra 100 | `Agfa Ultra100_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Agfa.Ultra100_LUT.pf3) |
| Agfacolor 40s | `Agfacolor_40s_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Agfacolor_40s_LUT.pf3) |
| Autochrome 50s | `Autochrome_50s_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Autochrome_50s_LUT.pf3) |
| Fuji Superia 800 | `Fuji_Superia_800_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Fuji_Superia_800_LUT.pf3) |
| Ilford Delta 400 | `Ilford Delta 400_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Ilford.Delta.400_LUT.pf3) |
| Ilford FP4 faded | `Ilford_FP4_faded_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Ilford_FP4_faded_LUT.pf3) |
| Kodachrome 70s | `Kodachrome_70s_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Kodachrome_70s_LUT.pf3) |
| Kodak Gold 200 | `Kodak_Gold_200_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Kodak_Gold_200_LUT.pf3) |
| Kodak Ultramax 400 | `Kodak_Ultramax_400_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Kodak_Ultramax_400_LUT.pf3) |
| Polaroid 669 | `Polaroid669_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Polaroid669_LUT.pf3) |
| Portra 400 | `Portra400_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Portra400_LUT.pf3) |
| Technicolor 2 | `Technicolor_2_LUT.pf3` | 33³ 12-bit LUT (`434,511` B) | [다운로드](https://github.com/StopOverthinking/Better-PictureStyle/releases/download/pf3-collection/Technicolor_2_LUT.pf3) |

---

## 새 `.pf3` 파일 추가 후 릴리스 갱신 방법 (관리자용)

1. 새로 제작 · 검증한 `.pf3` 파일을 이 `pf3/` 폴더에 넣습니다(파일명은 공백 없이 `_` 사용 권장).
2. 저장소 루트에서 아래 PowerShell 명령으로 전체 ZIP을 다시 묶고 `pf3-collection` 릴리스에 업로드합니다.

```powershell
$zip = Join-Path $env:TEMP "BetterPictureStyle_PF3_Collection.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
$files = Get-ChildItem -Path "pf3" -Filter "*.pf3" | Sort-Object Name
Compress-Archive -Path ($files | ForEach-Object { $_.FullName }) -DestinationPath $zip -CompressionLevel Optimal
gh release upload pf3-collection $zip ($files | ForEach-Object { $_.FullName }) --clobber
Remove-Item $zip -Force
```

3. `README.md` 와 `pf3/README.md` 표에 새 스타일 링크를 추가하고 커밋 · 푸시합니다.
