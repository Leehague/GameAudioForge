# Project Context — GameAudioForge (LLM-Target Game Audio Studio)

## 1. 프로젝트 개요 및 기술 스택
- 게임 전용 AI 음악/SFX 생성·후처리(심리스 루프·LUFS 정규화·무음 트리밍)·엔진 내보내기 통합 툴
- 스택: Python 3.11+, 단일 코어(core) + LLM용 CLI(--json) + 사람 검토용 GUI

## 2. 아키텍처 핵심 규칙
- Core / Provider Adapter / DSP / Exporter 4계층 분리 (Strategy & Adapter 패턴)
- 생성된 임시 음원은 `audio_staging/`에 저장하고 사용자 승인 시에만 타깃 게임으로 Export
- 모든 API 키는 `.env`(`.gitignore` 등록)로만 관리하며 코드에 하드코딩 금지

## 3. 검증 및 마무리 규칙
- 코드 수정 후 `pytest` 및 `python audio_tool.py ui --self-test`, `dry_run` 파이프라인 검증 실행
- 변경 시 `README.md` 동기화 후 Git 커밋/푸시   