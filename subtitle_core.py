import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

SRT_TIMESTAMP_RE = re.compile(
    r"^(?P<h>\d{2}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{3})$"
)

TRANSLATE_PRESERVE_RE = re.compile(
    r"(<[^>\n]+>|\{\\[^}\n]+\}|https?://\S+|www\.\S+|[\w.+-]+@[\w.-]+\.\w+)",
    re.IGNORECASE,
)

KHMER_EASY_REPLACEMENTS = [
    ("សូមធ្វើការជ្រើសរើស", "សូមជ្រើស"),
    ("សូមធ្វើការបញ្ចូល", "សូមបញ្ចូល"),
    ("សូមធ្វើការពិនិត្យ", "សូមពិនិត្យ"),
    ("បានធ្វើការ", "បាន"),
    ("កំពុងធ្វើការ", "កំពុង"),
    ("ជាមួយនឹង", "ជាមួយ"),
    ("ដោយសារតែ", "ព្រោះ"),
    ("នៅក្នុង", "ក្នុង"),
    ("អនុវត្តន៍", "អនុវត្ត"),
]

KHMER_SEMANTIC_TERMS = {
    "subtitle": "ចំណងជើងរង",
    "subtitles": "ចំណងជើងរង",
    "caption": "ចំណងជើងរង",
    "audio": "សំឡេង",
    "video": "វីដេអូ",
    "file": "ឯកសារ",
    "files": "ឯកសារ",
    "translate": "បកប្រែ",
    "translation": "ការបកប្រែ",
}


@dataclass
class SRTEntry:
    start_ms: int
    end_ms: int
    text: str
    pitch: int = 0
    speed: float = 1.0
    volume: int = 100
    voice: str = "Default"


def ts_to_ms(value: str) -> int:
    match = SRT_TIMESTAMP_RE.match(value.strip())
    if not match:
        raise ValueError(f"Invalid timestamp: {value}")
    parts = {k: int(v) for k, v in match.groupdict().items()}
    return ((parts["h"] * 60 + parts["m"]) * 60 + parts["s"]) * 1000 + parts["ms"]


def ms_to_ts(ms: int) -> str:
    ms = max(0, int(ms))
    hours, rem = divmod(ms, 3600000)
    minutes, rem = divmod(rem, 60000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def parse_srt(text: str) -> List[SRTEntry]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    blocks = re.split(r"\n\s*\n", normalized)
    entries: List[SRTEntry] = []

    for block in blocks:
        lines = [line for line in block.split("\n") if line.strip() != ""]
        if len(lines) < 2:
            continue

        if "-->" in lines[0]:
            time_line = lines[0]
            text_lines = lines[1:]
        else:
            if len(lines) < 3 or "-->" not in lines[1]:
                continue
            time_line = lines[1]
            text_lines = lines[2:]

        try:
            start_str, end_str = [part.strip() for part in time_line.split("-->", 1)]
            start_ms = ts_to_ms(start_str)
            end_ms = ts_to_ms(end_str)
        except ValueError:
            continue

        entries.append(
            SRTEntry(
                start_ms=start_ms,
                end_ms=end_ms,
                text="\n".join(text_lines).strip(),
            )
        )

    return entries


def build_srt(entries: List[SRTEntry]) -> str:
    chunks = []
    for idx, entry in enumerate(entries, start=1):
        chunks.append(
            "\n".join(
                [
                    str(idx),
                    f"{ms_to_ts(entry.start_ms)} --> {ms_to_ts(entry.end_ms)}",
                    entry.text.strip(),
                ]
            ).rstrip()
        )
    return "\n\n".join(chunks) + ("\n" if chunks else "")


def _mask_non_translatable_tokens(text: str) -> Tuple[str, Dict[str, str]]:
    replacements: Dict[str, str] = {}
    counter = 0

    def _replace(match: re.Match) -> str:
        nonlocal counter
        token = f"ZXQNT{counter:04d}QXZ"
        replacements[token] = match.group(0)
        counter += 1
        return token

    return TRANSLATE_PRESERVE_RE.sub(_replace, text), replacements


def _restore_non_translatable_tokens(text: str, replacements: Dict[str, str]) -> str:
    restored = text
    for token, original in replacements.items():
        restored = restored.replace(token, original)
    return restored


def _wrap_subtitle_text(text: str, max_chars: int = 42) -> str:
    lines = []
    for para in text.split("\n"):
        words = para.split(" ")
        current = ""
        for word in words:
            if not word:
                continue
            candidate = f"{current} {word}".strip() if current else word
            if len(candidate) <= max_chars or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        if not para.strip():
            lines.append("")
    return "\n".join(lines).strip()


def _postprocess_khmer_translation(text: str) -> str:
    out = text.replace("\r", "").strip()
    out = re.sub(r"[ \t]+", " ", out)
    out = re.sub(r"\s*\n\s*", "\n", out)
    out = re.sub(r"\s+([,.;:!?])", r"\1", out)
    out = re.sub(r"\s+([។៖!?])", r"\1", out)
    out = re.sub(r"([,.;:!?])([^\s\n])", r"\1 \2", out)
    out = re.sub(r"([។៖!?])([^\s\n])", r"\1 \2", out)
    out = re.sub(r"\s{2,}", " ", out)
    for src, dst in KHMER_EASY_REPLACEMENTS:
        out = out.replace(src, dst)
    out = _wrap_subtitle_text(out, max_chars=42)
    return out.strip()


def _apply_khmer_semantic_terms(source_text: str, translated_text: str) -> str:
    out = translated_text
    src_lower = (source_text or "").lower()
    for en_word, km_word in KHMER_SEMANTIC_TERMS.items():
        if en_word in src_lower and km_word not in out:
            out = re.sub(rf"\b{re.escape(en_word)}\b", km_word, out, flags=re.IGNORECASE)
    return out


def _infer_source_language(text: str) -> str:
    sample = (text or "").strip()
    if not sample:
        return "auto"
    if re.search(r"[\u1780-\u17FF]", sample):
        return "km"
    if re.search(r"[\u0E00-\u0E7F]", sample):
        return "th"
    if re.search(r"[\u3040-\u30FF]", sample):
        return "ja"
    if re.search(r"[\uAC00-\uD7AF]", sample):
        return "ko"
    if re.search(r"[\u4E00-\u9FFF]", sample):
        return "zh-CN"
    if re.search(r"[\u0400-\u04FF]", sample):
        return "ru"
    if re.search(r"[A-Za-z]", sample):
        return "en"
    return "auto"


def _translate_group_with_google(
    texts: List[str], target: str, source: str, batch_size: int, retries: int
) -> Dict[str, Optional[str]]:
    from deep_translator import GoogleTranslator

    translator = GoogleTranslator(source=source, target=target)
    translated_cache: Dict[str, Optional[str]] = {}
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        masked_batch = []
        restore_maps: List[Dict[str, str]] = []
        for src_text in batch:
            masked, restore_map = _mask_non_translatable_tokens(src_text)
            masked_batch.append(masked)
            restore_maps.append(restore_map)

        translated_masked: Optional[List[str]] = None
        for attempt in range(retries + 1):
            try:
                out = translator.translate_batch(masked_batch)
                if isinstance(out, list) and len(out) == len(masked_batch):
                    translated_masked = [t if isinstance(t, str) else str(t) for t in out]
                    break
            except Exception:
                if attempt < retries:
                    time.sleep(0.3 * (attempt + 1))

        if translated_masked is None:
            translated_masked = []
            for item in masked_batch:
                translated_item = None
                for attempt in range(retries + 1):
                    try:
                        translated_item = translator.translate(item)
                        break
                    except Exception:
                        if attempt < retries:
                            time.sleep(0.25 * (attempt + 1))
                translated_masked.append(translated_item if isinstance(translated_item, str) else "")

        for src_text, translated, restore_map in zip(batch, translated_masked, restore_maps):
            if not translated:
                translated_cache[src_text] = None
                continue
            restored = _restore_non_translatable_tokens(translated, restore_map)
            cleaned = restored.strip()
            if cleaned and target.lower().startswith("km"):
                cleaned = _apply_khmer_semantic_terms(src_text, cleaned)
                cleaned = _postprocess_khmer_translation(cleaned)
            translated_cache[src_text] = cleaned if cleaned else None

    return translated_cache


def translate_texts_with_google(
    texts: List[str], target: str, source: str = "auto", batch_size: int = 25, retries: int = 2
) -> Dict[str, Optional[str]]:
    unique_texts: List[str] = []
    seen = set()
    for text in texts:
        normalized = (text or "").strip()
        if normalized and normalized not in seen:
            seen.add(normalized)
            unique_texts.append(normalized)

    batch_size = max(1, int(batch_size))
    retries = max(0, int(retries))
    translated_cache: Dict[str, Optional[str]] = {}
    if not unique_texts:
        return translated_cache

    grouped: Dict[str, List[str]] = {}
    if source != "auto":
        grouped[source] = unique_texts
    else:
        for text in unique_texts:
            inferred = _infer_source_language(text)
            grouped.setdefault(inferred, []).append(text)

    for src_lang, lang_texts in grouped.items():
        if target.lower().startswith("km") and src_lang == "km":
            for text in lang_texts:
                translated_cache[text] = _postprocess_khmer_translation(text)
            continue

        try:
            translated_cache.update(
                _translate_group_with_google(
                    lang_texts,
                    target=target,
                    source=src_lang,
                    batch_size=batch_size,
                    retries=retries,
                )
            )
        except Exception:
            translated_cache.update(
                _translate_group_with_google(
                    lang_texts,
                    target=target,
                    source="auto",
                    batch_size=batch_size,
                    retries=retries,
                )
            )

    return translated_cache


def translate_srt_text(srt_text: str, target: str = "km", source: str = "auto") -> Tuple[str, int]:
    entries = parse_srt(srt_text)
    if not entries:
        raise ValueError("No valid SRT entries found.")

    cache = translate_texts_with_google(
        [entry.text for entry in entries],
        target=target,
        source=source,
        batch_size=22,
        retries=2,
    )

    changed = 0
    for entry in entries:
        translated = cache.get((entry.text or "").strip())
        if isinstance(translated, str) and translated:
            if translated != entry.text:
                changed += 1
            entry.text = translated

    return build_srt(entries), changed
