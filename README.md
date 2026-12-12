# GameAudioForge

게임 전용 AI 음악(BGM)·효과음(SFX)·UI 사운드 생성, DSP 후처리(심리스 루프·LUFS 정규화·무음 트리밍), 사람 검토용 GUI, 엔진/게임 매니페스트 Export 통합 스튜디오입니다.

- **단일 코어 (`src/game_audio_forge/core/`)** 위에 **LLM용 CLI (`--json`)**와 **사람 검토용 PySide6 GUI**가 올라가는 구조입니다.
- 생성된 임시 음원은 항상 `audio_staging/`에 `pending` 상태로 보관되며, **사람이 승인(`approved`)한 항목만** 타깃 게임 디렉터리로 Export 됩니다.

---

## 아키텍처 (4계층 분리 — Strategy & Adapter 패턴)

```text
GameAudioForge/
├── audio_tool.py                     # 루트 CLI & GUI 진입점
├── deploy/
│   ├── modal_app.py                  # Modal Serverless GPU 워커 (Stable Audio Open 1.0)
│   ├── colab_batch.ipynb             # Google Colab + Drive 배치 생성 노트북 (Smart Resume + LoRA 적용)
│   └── colab_train_lora.ipynb        # 국립국악원(공공누리 1유형) 기반 Stable Audio Open LoRA 전이 학습 노트북
├── docs/
│   ├── export_contract_jangbaek.md      # 제 1 고객(장백비록) Export 계약 샘플
│   ├── colab_jobs_jangbaek_sfx.json     # 장백비록 데모 전체 SFX/UI 전용 Colab 배치 (바인딩 100% 커버)
│   ├── flow_music_prompts_jangbaek.md   # 장백비록 데모 BGM 4곡 Google Flow Music 프롬프트 & Import 가이드
│   └── colab_jobs_jangbaek.sample.json  # BGM+SFX 혼합 Colab 배치 샘플
├── src/game_audio_forge/
│   ├── core/                         # 도메인 모델, 배치 스키마, .env 설정, StagingStore, AudioPipeline
│   ├── providers/                    # AudioProvider (MockAudioProvider, ModalAudioProvider)
│   ├── dsp/                          # 카테고리 프리셋, LUFS 정규화, True Peak 리미팅, 무음 트리밍, 심리스 루프
│   ├── exporters/                    # AudioExporter (JangbaekExporter, UniversalExporter)
│   └── ui/                           # PySide6 검토·승인 슬림 스튜디오 + 오프스크린 --self-test
└── tests/                            # pytest 검증 스위트
```

### DSP 카테고리 기본 프리셋

| Category | Target LUFS | True Peak | Seamless Loop | Silence Trim | Output Format |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `bgm` | `-16.0 LUFS` | `-1.0 dBTP` | Yes (`1.5s` Equal-Power) | No | `.ogg` (Vorbis) |
| `ambience` | `-18.0 LUFS` | `-1.0 dBTP` | Yes (`2.0s` Equal-Power) | No | `.ogg` (Vorbis) |
| `sfx` | `-12.0 LUFS` | `-1.0 dBTP` | No | Yes (`-45 dBFS`) | `.wav` (PCM 16-bit) |
| `ui` | `-18.0 LUFS` | `-1.0 dBTP` | No | Yes (`-45 dBFS`) | `.wav` (PCM 16-bit) |

---

## 설치 및 환경 설정

Python 3.11+ 환경이 필요합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[dev]
```

### API 키 설정 (`.env`)

모든 키와 엔드포인트는 `.env` 파일로만 관리하며 코드에 하드코딩하지 않습니다.

```powershell
Copy-Item .env.example .env
```

`.env`에 배포한 Modal 엔드포인트와 토큰을 입력합니다.

```env
MODAL_ENDPOINT_URL=https://<your-workspace>--game-audio-forge-stable-audio-stableaudioworker-generate.modal.run
MODAL_API_TOKEN=your-bearer-token
```

### Modal Serverless GPU 워커 배포 (Stable Audio Open 1.0)

`stabilityai/stable-audio-open-1.0`은 Hugging Face Gated 모델(Stability AI Community License, 연 매출 \$1M 미만 상업 무료)이므로 먼저 Hugging Face에서 모델 약관에 동의한 뒤 `HF_TOKEN`을 준비하세요.

```powershell
pip install -e .[modal]
modal secret create gaf-secrets HF_TOKEN=hf_xxx MODAL_API_TOKEN=your-bearer-token
modal deploy deploy/modal_app.py
```

### 권장 하이브리드 워크플로우 (장백비록 데모 — 추가 비용 \$0)

- **BGM (4곡)**: Google AI Pro 혜택의 **Google Flow Music**에서 [docs/flow_music_prompts_jangbaek.md](docs/flow_music_prompts_jangbaek.md) 프롬프트로 WAV/MP3 생성 → `audio_tool.py import`
- **SFX / UI (10종·12파일)**: **Google Colab + 5TB Drive**에서 `docs/colab_jobs_jangbaek_sfx.json`을 `MyDrive/GameAudioForge/jobs/colab_jobs.json`으로 업로드 후 [deploy/colab_batch.ipynb](deploy/colab_batch.ipynb) 실행 → `audio_tool.py import-batch`

1. 배치 작업 JSON을 검증 후 Google Drive의 `GameAudioForge/jobs/colab_jobs.json`으로 업로드합니다(`gdrive` CLI 또는 `--drive-dir` 로컬 동기화 폴더 모두 지원).

```powershell
# gdrive CLI로 바로 업로드/업데이트
python audio_tool.py batch-push --jobs jangbaek_gaf_batch.json --json

# 또는 Windows Google Drive 동기화 폴더(G:\) 사용 시
python audio_tool.py batch-push --jobs jangbaek_gaf_batch.json --drive-dir "G:\내 드라이브\GameAudioForge" --json
```

2. `deploy/colab_batch.ipynb`를 Google Colab에서 열고 GPU 런타임(T4/L4/A100)으로 **`모두 실행`**을 클릭합니다.
   - **`USE_DRIVE_MODEL_CACHE = True`**: 최초 1회 다운로드한 모델을 Drive(`MyDrive/GameAudioForge/models/`)에 영구 아카이브하고, 이후 세션에서는 **Drive → Colab 로컬 SSD(`/tmp`)로 순차 복사 후 오프라인 로드**하여 FUSE 병목 없이 버전 고정 실행합니다.
   - **`RESUME = True` (Smart Resume)**: 이미 완료된 `<id>.wav` + `<id>.meta.json`이 있더라도 **프롬프트나 시드가 변경되었거나 `"force": true`인 반려 항목은 자동 재생성**하고, 변경 없는 항목만 건너뜁니다. 모든 저장은 원자적(`.tmp` → rename)으로 수행됩니다.
   - **`outputs/_run_log.json` 자동 기록**: 성공·스킵·실패 항목과 에러 트레이스백을 실행 도중/종료 시 원자적으로 기록합니다.
3. 실행 결과·에러 로그 확인 및 결과물 일괄 다운로드/임포트:

```powershell
# Colab 실행 로그(_run_log.json) 원격 조회
python audio_tool.py batch-pull-log --json

# Drive outputs/에서 결과물 다운로드 (재생성 항목 덮어쓰기 시 --overwrite --ids ...)
python audio_tool.py batch-pull --json
python audio_tool.py batch-pull --overwrite --ids sfx_coin,sfx_shield_up --json

# 생성된 음원 일괄 DSP -> audio_staging/ 적재 (재생성 덮어쓰기 시 --overwrite --ids ...)
python audio_tool.py import-batch --dir audio_staging\colab_downloads --json
python audio_tool.py ui
```

### 조선 국악 LoRA 전이 학습 (국립국악원 디지털 국악음원 — 공공누리 제1유형)

1. [국립국악원 국악기 디지털 음원](https://www.gugak.go.kr)에 **회원 로그인** 후 원하는 국악기 WAV(가야금·대금·해금·편경·징·북 등 20~50개, 1회 최대 30개 선택)를 로컬 폴더(예: `.\gugak_raw\`)로 내려받습니다. *(공공누리 제1유형: 출처표시 조건 상업 이용·변형 가능)*
2. 로컬에서 44.1kHz 스테레오 통일 + 무음 트리밍 + 한글 국악기명→영어 캡션 자동 매핑 + `ATTRIBUTION.txt` 생성 후 Drive로 ZIP 업로드:

```powershell
python audio_tool.py dataset-prep --src .\gugak_raw --name joseon_gugak --trigger joseon_gugak --json
python audio_tool.py dataset-push --dir audio_staging\datasets\joseon_gugak --json
```

3. `deploy/colab_train_lora.ipynb`를 Colab GPU 런타임으로 열고 **`모두 실행`** 클릭:
   - VAE/T5 사전 인코딩 후 CPU 오프로딩으로 T4 15GB VRAM에서도 안정적으로 `StableAudioDiTModel` PEFT LoRA 학습
   - 학습 완료 시 `MyDrive/GameAudioForge/loras/joseon_gugak/`에 LoRA 어댑터 + 청취 샘플 저장 (`EXPORT_MERGED_PIPELINE=True` 선택 시 독립 병합 풀 모델도 `models/joseon_gugak/`에 저장)
4. 이후 `deploy/colab_batch.ipynb`에서 **`LORA_NAME = "joseon_gugak"`**을 지정하고 프롬프트에 트리거 워드(`joseon_gugak`)를 넣어 생성하면 전이 학습된 조선 국악 음색이 반영됩니다.

---

## 사용법 (CLI & GUI)

### 1. 오프라인 `dry_run` 생성 (GPU·네트워크 없이 파이프라인 검증)

```powershell
python audio_tool.py generate `
  --id bgm_title `
  --name "장백비록 메인 테마" `
  --category bgm `
  --prompt "epic korean traditional flute and drums, seamless loop" `
  --duration 30 `
  --bpm 86 `
  --dry-run --json
```

실제 Modal GPU 생성 시 `--dry-run` 플래그만 제거하면 됩니다.

### 2. 로컬 / CC0 음원 임포트 (동일 DSP + 스테이징 검토 흐름)

```powershell
python audio_tool.py import `
  --file .\raw_slash.wav `
  --id sfx_sword_slash_01 `
  --variant-of sfx_sword_slash `
  --name "기본 검격" `
  --category sfx `
  --source cc0_processed `
  --license CC0-1.0 --json
```

### 3. 스테이징 조회 및 승인/반려

```powershell
python audio_tool.py status --json
python audio_tool.py approve --id bgm_title --note "루프 경계 자연스러움" --json
python audio_tool.py reject --id sfx_test --note "초반 어택 약함, 재생성 필요" --json
```

### 4. 사람 검토용 PySide6 GUI 실행

```powershell
python audio_tool.py ui
```

- 좌측 큐에서 `pending` / `approved` / `rejected` 음원 선택
- 파형 확인 + **루프 경계 테스트(`Test Loop Seam`: 끝 2초 → 처음 2초 점프 재생)**
- `Approve` / `Reject` 노트 기록 후 하단에서 타깃 게임 디렉터리로 바로 Export

### 5. 승인 항목 Export (`jangbaek_audio_v1` / `universal`)

```powershell
# 제 1 고객(장백비록) 계약: data/audio.json (기존 buses/bindings 비파괴 병합) + assets/audio/{bgm,sfx}/
python audio_tool.py export --target-dir ..\JangbaekGame --format jangbaek --json

# 엔진 비종속 범용 계약: data/audio.json + audio/{category}/
python audio_tool.py export --target-dir ..\OtherGame --format universal --json
```

---

## 검증 명령어

```powershell
pytest
python audio_tool.py ui --self-test --json
```
