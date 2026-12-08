# 장백비록 데모 BGM — Google Flow Music 프롬프트 & Import 가이드

`docs/export_contract_jangbaek.md`에 정의된 4개 BGM 트랙을 **Google Flow Music (Google AI Pro)**에서 생성(WAV 또는 MP3 다운로드)한 뒤, `GameAudioForge`로 임포트해 **심리스 루프 + LUFS 정규화 + `.ogg` 변환**하는 실행 가이드입니다.

---

## 1. Google Flow Music 생성용 프롬프트 (4곡)

> 생성 팁: 보컬이 섞이지 않도록 프롬프트 끝에 `instrumental, no vocals`를 유지하고, 가능하면 **WAV**로 다운로드하세요(`.mp3`도 `soundfile`이 자동 지원합니다).

### ① `bgm_title` — 장백비록 메인 테마 (86 BPM, 목표 `-16 LUFS`)
```text
Epic East Asian martial arts fantasy RPG main theme, Korean daegeum bamboo flute carrying a noble melancholic melody, expressive gayageum plucked strings, warm sweeping orchestral strings, subtle deep buk drum pulses, misty Baekdu mountain atmosphere, cinematic and heroic, instrumental, no vocals, 86 BPM
```

### ② `bgm_unheung_town` — 운흥촌 산중 마을 (90 BPM, 목표 `-16 LUFS`)
```text
Peaceful Korean mountain village RPG town BGM, gentle acoustic gayageum and soft harp arpeggios, warm pastoral bamboo flute melody, calm morning mountain breeze feeling, cozy nostalgic East Asian fantasy village, smooth steady tempo suitable for looping, instrumental, no vocals, 90 BPM
```

### ③ `bgm_field_jangbaek` — 장백 산야 / 태백 숲 (104 BPM, 목표 `-16 LUFS`)
```text
Adventurous East Asian fantasy field exploration RPG BGM, rhythmic plucked traditional strings, lively bamboo flute motif, light frame drum percussion, sweeping highland wind atmosphere, steady travel momentum suitable for seamless looping, instrumental, no vocals, 104 BPM
```

### ④ `bgm_boss_dokkaebi` — 대도깨비 왕 쇠뿔 결전 (138 BPM, 목표 `-14 LUFS`)
```text
Intense East Asian action RPG boss battle music, thunderous taiko and janggu war drums, aggressive bowed haegeum and dramatic low brass hits, frantic martial arts duel tension, menacing folkloric goblin king atmosphere, driving rhythm suitable for looping, instrumental, no vocals, 138 BPM
```

---

## 2. 다운로드 후 로컬 Import 명령어 (PowerShell)

다운로드한 파일들을 예컨대 `.\downloads\` 폴더에 저장한 뒤 아래 명령어를 실행하면, **DSP 후처리(심리스 루프 + LUFS 정규화 + `.ogg`)**가 자동 적용되어 `audio_staging/`에 `pending` 상태로 들어갑니다.

```powershell
# ① 메인 테마
.\.venv\Scripts\python.exe audio_tool.py import `
  --file .\downloads\bgm_title.wav `
  --id bgm_title --name "장백비록 메인 테마" --category bgm `
  --source ai_google_flow --license Google-AI-Pro-Commercial `
  --bpm 86 --volume 0.85 --target-lufs -16.0 --json

# ② 운흥촌 마을
.\.venv\Scripts\python.exe audio_tool.py import `
  --file .\downloads\bgm_unheung_town.wav `
  --id bgm_unheung_town --name "운흥촌 산중 마을" --category bgm `
  --source ai_google_flow --license Google-AI-Pro-Commercial `
  --bpm 90 --volume 0.75 --target-lufs -16.0 --json

# ③ 장백 산야 / 숲
.\.venv\Scripts\python.exe audio_tool.py import `
  --file .\downloads\bgm_field_jangbaek.wav `
  --id bgm_field_jangbaek --name "장백 산야 테마" --category bgm `
  --source ai_google_flow --license Google-AI-Pro-Commercial `
  --bpm 104 --volume 0.80 --target-lufs -16.0 --json

# ④ 대도깨비 보스전
.\.venv\Scripts\python.exe audio_tool.py import `
  --file .\downloads\bgm_boss_dokkaebi.wav `
  --id bgm_boss_dokkaebi --name "대도깨비 왕 쇠뿔 결전" --category bgm `
  --source ai_google_flow --license Google-AI-Pro-Commercial `
  --bpm 138 --volume 0.90 --target-lufs -14.0 --json
```

---

## 3. 검수 및 장백비록 Export

```powershell
# PySide6 GUI로 파형 및 "끝 2초 → 처음 2초" 루프 경계 청취 후 Approve & Export
.\.venv\Scripts\python.exe audio_tool.py ui
```
