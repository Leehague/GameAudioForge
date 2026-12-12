"""Dataset preparation & Korean traditional instrument auto-captioning for LoRA fine-tuning."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

import numpy as np
from pydantic import BaseModel, Field
from scipy.signal import resample_poly
import soundfile as sf

from game_audio_forge.core.models import utc_now_iso
from game_audio_forge.dsp.processor import (
    ensure_stereo,
    load_audio,
    measure_true_peak_dbtp,
    save_audio,
    trim_silence,
)

SUPPORTED_AUDIO_EXTS = {".wav", ".flac", ".ogg", ".mp3"}

# Korean Gugak instrument dictionary (National Gugak Center KOGL Type 1 archives -> English acoustic tags)
GUGAK_INSTRUMENT_MAP: list[tuple[tuple[str, ...], str]] = [
    (("가야금", "gayageum"), "Korean traditional gayageum plucked 12-string silk zither"),
    (("거문고", "geomungo"), "Korean traditional geomungo deep plucked 6-string zither with bamboo plectrum"),
    (("대금", "daegeum"), "Korean traditional daegeum large bamboo transverse flute with buzzing membrane resonance"),
    (("소금", "sogeum"), "Korean traditional sogeum bright high-pitched small bamboo flute"),
    (("중금", "junggeum"), "Korean traditional junggeum warm mid-range bamboo flute"),
    (("단소", "danso"), "Korean traditional danso delicate vertical notched bamboo flute"),
    (("해금", "haegeum"), "Korean traditional haegeum expressive two-string bowed vertical fiddle"),
    (("아쟁", "ajaeng"), "Korean traditional ajaeng deep resonant bowed zither"),
    (("피리", "piri"), "Korean traditional piri double-reed bamboo oboe with nasal timbre"),
    (("태평소", "taepyeongso", "호적"), "Korean traditional taepyeongso piercing conical shawm horn"),
    (("생황", "saenghwang"), "Korean traditional saenghwang harmonic bamboo mouth organ"),
    (("비파", "bipa"), "Korean traditional bipa plucked lute"),
    (("양금", "yanggeum"), "Korean traditional yanggeum hammered metal-string dulcimer"),
    (("편경", "pyeongyeong"), "Korean traditional pyeongyeong noble resonant stone chime"),
    (("편종", "pyeonjong"), "Korean traditional pyeonjong ancient bronze bell chime"),
    (("특경", "teukgyeong"), "Korean traditional teukgyeong single resonant ceremonial stone chime"),
    (("특종", "teukjong"), "Korean traditional teukjong single deep ceremonial bronze bell"),
    (("범종", "종", "temple_bell"), "Korean traditional deep temple bronze bell resonance"),
    (("징", "jing"), "Korean traditional jing large resonant low bronze gong"),
    (("꽹과리", "kkwaenggwari"), "Korean traditional kkwaenggwari sharp metallic small brass gong"),
    (("장구", "장고", "janggu"), "Korean traditional janggu double-headed hourglass drum"),
    (("북", "좌고", "소리북", "buk"), "Korean traditional buk deep barrel drum strike"),
    (("소고", "sogo"), "Korean traditional sogo light hand frame drum"),
    (("목탁", "moktak"), "Korean traditional moktak crisp hollow wooden percussion tap"),
    (("박", "bak"), "Korean traditional bak crisp ceremonial wooden clapper"),
    (("어", "축", "chuk"), "Korean traditional ceremonial wooden percussion"),
    (("판소리", "창", "가곡", "시조"), "Korean traditional vocal articulation"),
]

# Playing technique / style hints commonly found in Gugak filenames
GUGAK_STYLE_MAP: list[tuple[tuple[str, ...], str]] = [
    (("산조", "sanjo"), "expressive solo sanjo style"),
    (("정악", "jeongak"), "dignified court jeongak style"),
    (("농현", "nonghyeon"), "vibrato bending ornament"),
    (("연타", "연주", "roll"), "rapid rhythmic roll"),
    (("단음", "단타", "single"), "single clean isolated hit"),
    (("여운", "잔향", "decay"), "long natural resonant decay"),
    (("강타", "세게", "forte", "ff"), "strong powerful strike"),
    (("약타", "여리게", "piano", "pp"), "soft delicate articulation"),
    (("글리산도", "훑기", "gliss"), "sweeping ascending glissando"),
    (("장단", "jangdan"), "traditional Korean rhythmic phrase"),
]


class DatasetClipRecord(BaseModel):
    """Single preprocessed clip entry in `metadata.jsonl` for LoRA training."""

    file_name: str
    prompt: str
    duration_sec: float
    sample_rate: int
    source_file: str
    license: str = "KOGL-Type-1"


class DatasetPrepSummary(BaseModel):
    """Structured summary returned by `prepare_gugak_dataset` and `dataset-prep --json`."""

    dataset_name: str
    source_dir: str
    output_dir: str
    trigger_word: str
    clip_count: int
    skipped_files: list[dict[str, str]] = Field(default_factory=list)
    total_duration_sec: float = 0.0
    metadata_path: str
    attribution_path: str


def build_gugak_caption(
    file_path: Path,
    *,
    trigger_word: str = "joseon_gugak",
) -> str:
    """Infer an English acoustic training caption from Korean/English Gugak file & parent names."""

    searchable = f"{file_path.parent.name} {file_path.stem}".lower()

    matched_instruments: list[str] = []
    for keywords, desc in GUGAK_INSTRUMENT_MAP:
        if any(kw in searchable for kw in keywords):
            matched_instruments.append(desc)

    matched_styles: list[str] = []
    for keywords, desc in GUGAK_STYLE_MAP:
        if any(kw in searchable for kw in keywords):
            matched_styles.append(desc)

    parts: list[str] = []
    if trigger_word.strip():
        parts.append(trigger_word.strip())
    if matched_instruments:
        parts.append(", ".join(matched_instruments[:2]))
    else:
        parts.append("Korean traditional Joseon dynasty acoustic instrument sound")
    if matched_styles:
        parts.append(", ".join(matched_styles[:2]))
    parts.append("authentic acoustic studio recording, clean dry sound")
    return ", ".join(parts)


def _resample_if_needed(samples: np.ndarray, src_sr: int, target_sr: int) -> np.ndarray:
    if src_sr == target_sr:
        return ensure_stereo(samples)
    gcd = int(np.gcd(src_sr, target_sr))
    up = target_sr // gcd
    down = src_sr // gcd
    resampled = resample_poly(ensure_stereo(samples).astype(np.float64), up=up, down=down, axis=0)
    return np.clip(resampled, -1.0, 1.0).astype(np.float32)


def _peak_normalize(samples: np.ndarray, target_dbtp: float = -1.0) -> np.ndarray:
    arr = ensure_stereo(samples).astype(np.float64)
    if arr.size == 0:
        return arr.astype(np.float32)
    tp = measure_true_peak_dbtp(arr)
    if tp <= -60.0:
        return arr.astype(np.float32)
    gain_db = float(np.clip(target_dbtp - tp, -24.0, 24.0))
    out = arr * (10.0 ** (gain_db / 20.0))
    return np.clip(out, -1.0, 1.0).astype(np.float32)


def _slugify_stem(index: int, stem: str) -> str:
    ascii_part = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem).strip("_")
    if ascii_part:
        ascii_part = ascii_part[:40]
        return f"clip_{index:04d}_{ascii_part}"
    return f"clip_{index:04d}"


def _collect_audio_files(source_dir: Path, extract_root: Path) -> list[Path]:
    """Collect audio files recursively, auto-extracting any ZIP archives found in source_dir."""

    collected: list[Path] = []
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        ext = path.suffix.lower()
        if ext in SUPPORTED_AUDIO_EXTS:
            collected.append(path)
        elif ext == ".zip":
            sub_dir = extract_root / path.stem
            sub_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(path, "r") as zf:
                zf.extractall(sub_dir)
            for inner in sorted(sub_dir.rglob("*")):
                if inner.is_file() and inner.suffix.lower() in SUPPORTED_AUDIO_EXTS:
                    collected.append(inner)
    return collected


def prepare_gugak_dataset(
    source_dir: Path,
    output_dir: Path,
    *,
    dataset_name: str = "joseon_gugak",
    trigger_word: str = "joseon_gugak",
    target_sample_rate: int = 44100,
    min_duration_sec: float = 0.2,
    max_duration_sec: float = 15.0,
    silence_threshold_db: float = -45.0,
    license_name: str = "KOGL-Type-1 (National Gugak Center)",
) -> DatasetPrepSummary:
    """Preprocess raw Gugak WAV/ZIP downloads into a LoRA-ready dataset folder.

    Produces:
    - `<output_dir>/audio/*.wav` (44.1kHz stereo, silence-trimmed, peak-normalized)
    - `<output_dir>/metadata.jsonl` (one JSON record per clip with English caption + duration)
    - `<output_dir>/dataset_info.json`
    - `<output_dir>/ATTRIBUTION.txt` (KOGL Type 1 attribution notice)
    """

    src = Path(source_dir)
    if not src.exists() or not src.is_dir():
        raise FileNotFoundError(f"Dataset source directory not found: {src}")

    dst = Path(output_dir)
    audio_out = dst / "audio"
    audio_out.mkdir(parents=True, exist_ok=True)

    records: list[DatasetClipRecord] = []
    skipped: list[dict[str, str]] = []
    total_duration = 0.0

    with tempfile.TemporaryDirectory(prefix="gaf_gugak_unzip_") as unzip_tmp:
        audio_files = _collect_audio_files(src, Path(unzip_tmp))
        if not audio_files:
            raise ValueError(f"No supported audio files ({', '.join(sorted(SUPPORTED_AUDIO_EXTS))}) found in {src}")

        clip_idx = 0
        for audio_path in audio_files:
            try:
                samples, sr = load_audio(audio_path)
                samples = _resample_if_needed(samples, sr, target_sample_rate)
                trimmed, _, _ = trim_silence(
                    samples,
                    target_sample_rate,
                    threshold_db=silence_threshold_db,
                    pad_ms=15.0,
                )
                dur = trimmed.shape[0] / float(target_sample_rate)
                if dur < min_duration_sec:
                    skipped.append(
                        {"file": audio_path.name, "reason": f"Too short after trim ({dur:.3f}s < {min_duration_sec}s)"}
                    )
                    continue

                # Clamp or slice long clips to max_duration_sec (keeps LoRA memory bounded on T4)
                max_samples = int(round(max_duration_sec * target_sample_rate))
                if trimmed.shape[0] > max_samples:
                    trimmed = trimmed[:max_samples]
                    # Apply 50ms smooth fade-out when truncated
                    fade_n = min(int(0.05 * target_sample_rate), trimmed.shape[0] // 4)
                    if fade_n > 1:
                        trimmed[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)[:, None]
                    dur = trimmed.shape[0] / float(target_sample_rate)

                normalized = _peak_normalize(trimmed, target_dbtp=-1.0)
                clip_idx += 1
                out_name = f"{_slugify_stem(clip_idx, audio_path.stem)}.wav"
                save_audio(audio_out / out_name, normalized, target_sample_rate, fmt="wav")

                # Allow optional sidecar `.txt` manual caption override next to source WAV
                sidecar_txt = audio_path.with_suffix(".txt")
                if sidecar_txt.exists():
                    caption = sidecar_txt.read_text(encoding="utf-8").strip()
                    if trigger_word.strip() and trigger_word.strip() not in caption:
                        caption = f"{trigger_word.strip()}, {caption}"
                else:
                    caption = build_gugak_caption(audio_path, trigger_word=trigger_word)

                records.append(
                    DatasetClipRecord(
                        file_name=f"audio/{out_name}",
                        prompt=caption,
                        duration_sec=round(dur, 3),
                        sample_rate=target_sample_rate,
                        source_file=audio_path.name,
                        license=license_name,
                    )
                )
                total_duration += dur
            except Exception as exc:
                skipped.append({"file": audio_path.name, "reason": str(exc)})

    metadata_path = dst / "metadata.jsonl"
    metadata_lines = [rec.model_dump_json() for rec in records]
    metadata_path.write_text("\n".join(metadata_lines) + ("\n" if metadata_lines else ""), encoding="utf-8")

    info_doc = {
        "schema_version": "gaf_lora_dataset_v1",
        "dataset_name": dataset_name,
        "trigger_word": trigger_word,
        "target_sample_rate": target_sample_rate,
        "clip_count": len(records),
        "total_duration_sec": round(total_duration, 2),
        "license": license_name,
        "created_at": utc_now_iso(),
    }
    (dst / "dataset_info.json").write_text(
        json.dumps(info_doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    attribution_path = dst / "ATTRIBUTION.txt"
    attribution_path.write_text(
        "본 데이터셋 및 전이 학습 어댑터는 국립국악원에서 작성하여 공공누리 제1유형(출처표시)으로\n"
        "개방한 '국악기 디지털 음원'을 포함하여 제작되었습니다.\n"
        "출처: 국립국악원 (https://www.gugak.go.kr) — 공공누리 제1유형 (상업적 이용·변형 가능, 출처표시)\n"
        f"생성 시각: {utc_now_iso()}\n",
        encoding="utf-8",
    )

    return DatasetPrepSummary(
        dataset_name=dataset_name,
        source_dir=str(src),
        output_dir=str(dst),
        trigger_word=trigger_word,
        clip_count=len(records),
        skipped_files=skipped,
        total_duration_sec=round(total_duration, 2),
        metadata_path=str(metadata_path),
        attribution_path=str(attribution_path),
    )


def pack_dataset_zip(dataset_dir: Path, zip_path: Path) -> Path:
    """Package a prepared LoRA dataset folder into a single portable ZIP for Drive upload."""

    root = Path(dataset_dir)
    if not (root / "metadata.jsonl").exists():
        raise FileNotFoundError(
            f"Prepared dataset metadata.jsonl not found in {root}. Run `audio_tool.py dataset-prep` first."
        )
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = zip_path.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(root.rglob("*")):
            if file_path.is_file():
                zf.write(file_path, arcname=file_path.relative_to(root).as_posix())
    tmp_zip.replace(zip_path)
    return zip_path
