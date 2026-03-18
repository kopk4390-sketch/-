import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PyQt5.QtCore import QThread, Qt, QRectF, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontDatabase, QPainter, QPen
from PyQt5.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QComboBox,
    QSlider,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

APP_QSS = """
* { font-family: "Khmer OS Battambang", "Noto Sans Khmer UI", "Noto Sans Khmer", "Leelawadee UI", "Khmer OS Siemreap", "Segoe UI Variable Text", "Segoe UI", Arial; }
QMainWindow { background: #f3f6fb; }
QLabel { color: #1e2a3a; }
QPushButton, QComboBox, QLineEdit, QTextEdit { font-size: 13px; font-weight: 500; }

#HeaderTitle {
    font-size: 30px;
    font-weight: 800;
    color: #1e73ff;
}
#HeaderSubtitle {
    font-size: 14px;
    color: #6b778a;
}

#Card {
    background: #ffffff;
    border: 1px solid #e6edf6;
    border-radius: 14px;
}

#InnerCard {
    background: #ffffff;
    border: 1px solid #eef3fb;
    border-radius: 12px;
}

#BillingBtn {
    background: #ffffff;
    border: 1px solid #dbe6f7;
    border-radius: 10px;
    padding: 6px 10px;
    font-weight: 600;
    color: #1f6fff;
}
#BillingBtn:hover { background: #f5f9ff; }

#SectionLabel {
    font-size: 13px;
    color: #7a879a;
    font-weight: 700;
}

#MetricTitle {
    font-size: 12px;
    color: #7a879a;
    font-weight: 700;
}
#MetricValue {
    font-size: 14px;
    color: #1e2a3a;
    font-weight: 600;
}

QProgressBar {
    border: 0;
    background: #eef3fb;
    border-radius: 6px;
    height: 10px;
}
QProgressBar::chunk {
    background: #1e73ff;
    border-radius: 6px;
}

#DropZone {
    background: #f8fbff;
    border: 2px dashed #b9c9ea;
    border-radius: 14px;
}
#DropTitle {
    font-size: 36px;
    font-weight: 800;
    color: #203a66;
}
#DropHint {
    font-size: 14px;
    color: #6b778a;
}

#BlueNote {
    background: #f1f6ff;
    border: 1px solid #dbe6ff;
    border-radius: 14px;
}

#NoteTitle {
    font-size: 15px;
    font-weight: 800;
    color: #203a66;
}
#NoteText {
    font-size: 14px;
    color: #5b6a80;
}

#TimelineBar {
    background: #ffffff;
    border: 1px solid #eef3fb;
    border-radius: 12px;
}

#PrimaryBtn {
    background: #1e73ff;
    border: 0;
    color: #ffffff;
    border-radius: 10px;
    padding: 8px 14px;
    min-height: 36px;
    font-weight: 600;
}
#PrimaryBtn:hover { background: #1664e6; }

#GhostBtn {
    background: #ffffff;
    border: 1px solid #dbe6f7;
    border-radius: 10px;
    padding: 8px 14px;
    min-height: 36px;
    font-weight: 600;
    color: #203a66;
}
#GhostBtn:hover { background: #f5f9ff; }

#FooterText {
    font-size: 13px;
    color: #93a0b4;
}

QTextEdit {
    background: #ffffff;
    border: 1px solid #dbe6f7;
    border-radius: 12px;
    padding: 10px 12px;
}

QTextEdit:focus {
    border: 1px solid #1e73ff;
}
"""

SRT_TIMESTAMP_RE = re.compile(
    r"^(?P<h>\d{2}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{3})$"
)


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

        entries.append(SRTEntry(start_ms=start_ms, end_ms=end_ms, text="\n".join(text_lines).strip()))

    return entries


def build_srt(entries: List[SRTEntry]) -> str:
    chunks = []
    for idx, entry in enumerate(entries, start=1):
        text = entry.text.strip()
        chunks.append(
            "\n".join(
                [
                    str(idx),
                    f"{ms_to_ts(entry.start_ms)} --> {ms_to_ts(entry.end_ms)}",
                    text,
                ]
            ).rstrip()
        )
    return "\n\n".join(chunks) + ("\n" if chunks else "")


TRANSLATE_PRESERVE_RE = re.compile(
    r"(<[^>\n]+>|\{\\[^}\n]+\}|https?://\S+|www\.\S+|[\w.+-]+@[\w.-]+\.\w+)",
    re.IGNORECASE,
)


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
                _translate_group_with_google(lang_texts, target=target, source=src_lang, batch_size=batch_size, retries=retries)
            )
        except Exception:
            # If language-specific translation fails, retry this group with auto source.
            translated_cache.update(
                _translate_group_with_google(lang_texts, target=target, source="auto", batch_size=batch_size, retries=retries)
            )

    return translated_cache


class MetricBox(QFrame):
    def __init__(self, title: str, value: str, progress: int = 30, parent=None):
        super().__init__(parent)
        self.setObjectName("InnerCard")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        top = QHBoxLayout()
        lbl_title = QLabel(title)
        lbl_title.setObjectName("MetricTitle")
        lbl_value = QLabel(value)
        lbl_value.setObjectName("MetricValue")
        top.addWidget(lbl_title)
        top.addStretch(1)
        top.addWidget(lbl_value)
        root.addLayout(top)

        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(max(0, min(100, progress)))
        bar.setTextVisible(False)
        bar.setFixedHeight(10)
        root.addWidget(bar)


class DropZone(QFrame):
    filesDropped = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(230)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignCenter)

        self.icon = QLabel("បញ្ចូលឯកសារ")
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setStyleSheet("font-size: 18px; font-weight: 700; color: #1e73ff;")
        layout.addWidget(self.icon)

        self.title = QLabel("ទម្លាក់ឯកសារ SRT និង MP3 នៅទីនេះ")
        self.title.setObjectName("DropTitle")
        self.title.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.title)

        self.hint = QLabel("អ្នកអាចអូសឯកសារមកទម្លាក់ ឬចុចប៊ូតុងខាងក្រោមដើម្បីជ្រើស។")
        self.hint.setObjectName("DropHint")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        self.file_info = QLabel("SRT: មិនទាន់ជ្រើស | MP3: មិនទាន់ជ្រើស")
        self.file_info.setObjectName("DropHint")
        self.file_info.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.file_info)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.btn_pick_srt = QPushButton("ជ្រើស SRT")
        self.btn_pick_srt.setObjectName("GhostBtn")
        self.btn_pick_mp3 = QPushButton("ជ្រើស MP3")
        self.btn_pick_mp3.setObjectName("GhostBtn")
        self.btn_start = QPushButton("ផ្ទុក / ចាប់ផ្តើម")
        self.btn_start.setObjectName("PrimaryBtn")
        btn_row.addWidget(self.btn_pick_srt)
        btn_row.addWidget(self.btn_pick_mp3)
        btn_row.addWidget(self.btn_start)
        layout.addLayout(btn_row)

    def set_selected_files(self, srt_path: Optional[Path], mp3_path: Optional[Path]) -> None:
        srt_name = srt_path.name if srt_path else "មិនទាន់ជ្រើស"
        mp3_name = mp3_path.name if mp3_path else "មិនទាន់ជ្រើស"
        self.file_info.setText(f"SRT: {srt_name} | MP3: {mp3_name}")

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setStyleSheet("#DropZone{background:#eef6ff;border:2px dashed #1e73ff;border-radius:14px;}")
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.setStyleSheet("")
        event.accept()

    def dropEvent(self, event):
        self.setStyleSheet("")
        paths = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local:
                paths.append(local)
        if paths:
            self.filesDropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()


class TimelinePreviewWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries: List[SRTEntry] = []
        self.zoom_px_per_sec = 80
        self.track_height = 44
        self.track_gap = 10
        self.left_pad = 12
        self.right_pad = 12
        self.top_pad = 24
        self.bottom_pad = 10
        self.ruler_step_sec = 1.0
        self.playhead_ms = 0
        self.dark_theme = True
        self.label_color = QColor("#f5f8ff")
        self.palette_index = 0
        self.palettes = [
            ("#8b5cf6", "#60a5fa"),
            ("#ef4444", "#f59e0b"),
            ("#22c55e", "#06b6d4"),
            ("#f43f5e", "#6366f1"),
        ]
        self.setMinimumHeight(140)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_entries(self, entries: List[SRTEntry]) -> None:
        self.entries = list(entries)
        if self.playhead_ms > self._max_end_ms():
            self.playhead_ms = self._max_end_ms()
        self._update_canvas_size()
        self.update()

    def set_zoom_px_per_sec(self, value: int) -> None:
        self.zoom_px_per_sec = max(20, min(400, int(value)))
        self._update_canvas_size()
        self.update()

    def set_track_height(self, value: int) -> None:
        self.track_height = max(24, min(90, int(value)))
        self._update_canvas_size()
        self.update()

    def set_playhead_ratio(self, ratio: float) -> None:
        ratio = max(0.0, min(1.0, float(ratio)))
        self.playhead_ms = int(self._max_end_ms() * ratio)
        self.update()

    def toggle_theme(self) -> None:
        self.dark_theme = not self.dark_theme
        if self.dark_theme:
            self.label_color = QColor("#f5f8ff")
        else:
            self.label_color = QColor("#132238")
        self.update()

    def cycle_palette(self) -> None:
        self.palette_index = (self.palette_index + 1) % len(self.palettes)
        self.update()

    def cycle_label_color(self) -> None:
        options = ["#f5f8ff", "#d1fae5", "#fde68a", "#e0e7ff", "#132238"]
        current = self.label_color.name().lower()
        try:
            idx = options.index(current)
        except ValueError:
            idx = 0
        self.label_color = QColor(options[(idx + 1) % len(options)])
        self.update()

    def _max_end_ms(self) -> int:
        if not self.entries:
            return 10000
        return max(1000, max(e.end_ms for e in self.entries))

    def _seconds_to_x(self, seconds: float) -> float:
        return self.left_pad + seconds * self.zoom_px_per_sec

    def _update_canvas_size(self) -> None:
        total_sec = self._max_end_ms() / 1000.0
        width = int(self.left_pad + self.right_pad + total_sec * self.zoom_px_per_sec)
        height = self.top_pad + (self.track_height * 2) + self.track_gap + self.bottom_pad
        self.setMinimumSize(max(420, width), max(110, height))
        self.resize(self.minimumSize())

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        if self.dark_theme:
            bg = QColor("#0f172a")
            ruler_bg = QColor("#10192f")
            grid = QColor("#273449")
            track_bg = QColor("#111b2f")
            border = QColor("#2b3952")
            time_color = QColor("#aab8d0")
        else:
            bg = QColor("#f4f8ff")
            ruler_bg = QColor("#edf3ff")
            grid = QColor("#d6e0f2")
            track_bg = QColor("#ffffff")
            border = QColor("#c8d5ea")
            time_color = QColor("#51627c")

        p.fillRect(self.rect(), bg)
        p.fillRect(0, 0, self.width(), self.top_pad, ruler_bg)

        p.setPen(QPen(grid, 1, Qt.DotLine))
        total_sec = max(1.0, self._max_end_ms() / 1000.0)
        x = self.left_pad
        while x < self.width() - self.right_pad + 1:
            p.drawLine(int(x), self.top_pad, int(x), self.height())
            x += self.zoom_px_per_sec * self.ruler_step_sec

        p.setPen(QPen(time_color, 1))
        p.setFont(self.font())
        sec = 0
        x = self.left_pad
        while x < self.width() - self.right_pad + 1:
            p.drawText(int(x) + 4, 14, f"{sec}s")
            sec += int(self.ruler_step_sec)
            x += self.zoom_px_per_sec * self.ruler_step_sec

        track_y1 = self.top_pad + 4
        track_y2 = track_y1 + self.track_height + self.track_gap
        p.setPen(QPen(border, 1))
        p.setBrush(track_bg)
        p.drawRoundedRect(QRectF(4, track_y1 - 2, self.width() - 8, self.track_height + 4), 8, 8)
        p.drawRoundedRect(QRectF(4, track_y2 - 2, self.width() - 8, self.track_height + 4), 8, 8)

        c1, c2 = self.palettes[self.palette_index]
        block_colors = [QColor(c1), QColor(c2)]
        lanes = [track_y1, track_y2]
        fm = p.fontMetrics()

        for idx, e in enumerate(self.entries):
            lane_y = lanes[idx % 2]
            x1 = self._seconds_to_x(e.start_ms / 1000.0)
            x2 = self._seconds_to_x(e.end_ms / 1000.0)
            w = max(24.0, x2 - x1)
            rect = QRectF(x1, lane_y, w, self.track_height)
            p.setPen(Qt.NoPen)
            p.setBrush(block_colors[idx % len(block_colors)])
            p.drawRoundedRect(rect, 8, 8)

            p.setPen(self.label_color)
            title = (e.text or "").replace("\n", " ").strip()
            duration = f"{e.start_ms/1000:.1f}-{e.end_ms/1000:.1f}s"
            title = fm.elidedText(title, Qt.ElideRight, max(8, int(w) - 14))
            p.drawText(int(rect.x()) + 8, int(rect.y()) + 18, title)
            p.drawText(int(rect.x()) + 8, int(rect.y()) + self.track_height - 8, duration)

        play_x = self._seconds_to_x(self.playhead_ms / 1000.0)
        p.setPen(QPen(QColor("#ef4444"), 2))
        p.drawLine(int(play_x), 0, int(play_x), self.height())
        p.setBrush(QColor("#ef4444"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(play_x - 7, 1, 14, 8), 3, 3)


class TimelinePanel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TimelineBar")
        self.setMinimumHeight(280)
        self._suppress_preview_sync = False
        self._preview_enabled = False
        self._lang_options = [
            ("ស្វ័យប្រវត្តិ", "auto"),
            ("អង់គ្លេស", "en"),
            ("ខ្មែរ", "km"),
            ("ថៃ", "th"),
            ("វៀតណាម", "vi"),
            ("ចិន (zh-CN)", "zh-CN"),
            ("ជប៉ុន", "ja"),
            ("កូរ៉េ", "ko"),
            ("អេស្ប៉ាញ", "es"),
            ("បារាំង", "fr"),
            ("អាល្លឺម៉ង់", "de"),
            ("អ៊ីតាលី", "it"),
            ("រុស្ស៊ី", "ru"),
        ]

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        lbl = QLabel("តារាងពេលវេលា / កែសម្រួលចំណងជើងរង")
        lbl.setStyleSheet("font-weight:600;color:#203a66;font-size:19px;")
        header.addWidget(lbl)
        header.addStretch(1)

        self.search = QLineEdit()
        self.search.setPlaceholderText("ស្វែងរកអត្ថបទចំណងជើងរង...")
        self.search.setFixedWidth(260)
        self.search.setStyleSheet(
            "QLineEdit{background:#ffffff;border:1px solid #dbe6f7;border-radius:10px;padding:8px 10px;}"
        )
        header.addWidget(self.search)
        root.addLayout(header)

        # Keep controls for internal workflow, but remove this row from UI.
        self.video_lang_src = QComboBox()
        self.video_lang_dst = QComboBox()
        for label, code in self._lang_options:
            self.video_lang_src.addItem(label, code)
            self.video_lang_dst.addItem(label, code)
        self.video_lang_dst.insertItem(0, "រក្សាភាសាដើម", "none")
        self.video_lang_dst.setCurrentIndex(0)
        src_idx = self.video_lang_src.findData("en")
        if src_idx >= 0:
            self.video_lang_src.setCurrentIndex(src_idx)

        self.video_lang_src.setFixedWidth(170)
        self.video_lang_dst.setFixedWidth(170)
        self.video_lang_src.setStyleSheet(
            "QComboBox{padding:7px 28px 7px 10px;border:1px solid #dbe6f7;border-radius:8px;}"
        )
        self.video_lang_dst.setStyleSheet(
            "QComboBox{padding:7px 28px 7px 10px;border:1px solid #dbe6f7;border-radius:8px;}"
        )

        self.btn_video_import = QPushButton("នាំចូលវីដេអូ + បម្លែងជាអត្ថបទ")
        self.btn_video_import.setObjectName("PrimaryBtn")
        self.btn_video_import.setFixedHeight(38)

        preview_card = QFrame()
        preview_card.setObjectName("InnerCard")
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.setContentsMargins(10, 10, 10, 10)
        preview_layout.setSpacing(8)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(QLabel("មើលជាមុន"))
        self.btn_theme = QPushButton("រចនាបថ: ងងឹត")
        self.btn_theme.setObjectName("GhostBtn")
        self.btn_theme.setFixedHeight(30)
        self.btn_palette = QPushButton("ពណ៌ប្លុក")
        self.btn_palette.setObjectName("GhostBtn")
        self.btn_palette.setFixedHeight(30)
        self.btn_label_color = QPushButton("ពណ៌អក្សរ")
        self.btn_label_color.setObjectName("GhostBtn")
        self.btn_label_color.setFixedHeight(30)
        self.zoom_value = QLabel("ពង្រីក 80 px/s")
        self.track_value = QLabel("កម្ពស់ 44")
        self.playhead_value = QLabel("ក្បាលចាក់ 0%")
        for w in (self.btn_theme, self.btn_palette, self.btn_label_color):
            controls.addWidget(w)
        controls.addSpacing(6)
        controls.addWidget(self.zoom_value)
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(30, 220)
        self.zoom_slider.setValue(80)
        self.zoom_slider.setFixedWidth(140)
        controls.addWidget(self.zoom_slider)
        controls.addWidget(self.track_value)
        self.track_slider = QSlider(Qt.Horizontal)
        self.track_slider.setRange(28, 84)
        self.track_slider.setValue(44)
        self.track_slider.setFixedWidth(110)
        controls.addWidget(self.track_slider)
        controls.addWidget(self.playhead_value)
        self.playhead_slider = QSlider(Qt.Horizontal)
        self.playhead_slider.setRange(0, 100)
        self.playhead_slider.setValue(0)
        self.playhead_slider.setFixedWidth(130)
        controls.addWidget(self.playhead_slider)
        controls.addStretch(1)
        preview_layout.addLayout(controls)

        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(False)
        self.preview_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.preview_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.preview_scroll.setFrameShape(QFrame.NoFrame)
        self.preview_scroll.setMinimumHeight(150)
        self.timeline_preview = TimelinePreviewWidget()
        self.preview_scroll.setWidget(self.timeline_preview)
        preview_layout.addWidget(self.preview_scroll)
        root.addWidget(preview_card)
        self.preview_card = preview_card
        self.preview_card.hide()

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["ចាប់ផ្តើម", "បញ្ចប់", "អត្ថបទ", "Pitch", "Speed", "Vol", "Voice"])
        self.table.verticalHeader().setVisible(False)
        self.table.setStyleSheet(
            """
            QTableWidget{background:#ffffff;border:1px solid #eef3fb;border-radius:10px; gridline-color:#eef3fb;}
            QHeaderView::section{background:#f7faff;border:0;border-bottom:1px solid #eef3fb;
                                 padding:8px;font-weight:600;font-size:13px;color:#5b6a80;}
            QTableWidget::item{padding:6px;}
            """
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.verticalHeader().setMinimumSectionSize(34)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 110)
        self.table.setColumnWidth(1, 110)
        self.table.setColumnWidth(3, 66)
        self.table.setColumnWidth(4, 70)
        self.table.setColumnWidth(5, 62)
        self.table.setColumnWidth(6, 92)
        root.addWidget(self.table)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.btn_add = QPushButton("បន្ថែមជួរ")
        self.btn_add.setObjectName("GhostBtn")
        self.btn_remove = QPushButton("លុបជួរដែលបានជ្រើស")
        self.btn_remove.setObjectName("GhostBtn")
        self.btn_translate_kh = QPushButton("បកប្រែ -> ខ្មែរ (ងាយយល់)")
        self.btn_translate_kh.setObjectName("GhostBtn")
        self.btn_cancel_translate = QPushButton("បោះបង់ការបកប្រែ")
        self.btn_cancel_translate.setObjectName("GhostBtn")
        self.btn_cancel_translate.setEnabled(False)
        self.btn_audio = QPushButton("បង្កើតឯកសារសំឡេងតូចៗ")
        self.btn_audio.setObjectName("GhostBtn")
        self.btn_render = QPushButton("នាំចេញ SRT")
        self.btn_render.setObjectName("PrimaryBtn")
        btns.addWidget(self.btn_add)
        btns.addWidget(self.btn_remove)
        btns.addWidget(self.btn_translate_kh)
        btns.addWidget(self.btn_cancel_translate)
        btns.addWidget(self.btn_audio)
        btns.addStretch(1)
        btns.addWidget(self.btn_render)
        root.addLayout(btns)

        self.search.textChanged.connect(self.filter_rows)
        self.table.itemChanged.connect(self._sync_timeline_preview)
        self.btn_theme.clicked.connect(self._toggle_preview_theme)
        self.btn_palette.clicked.connect(self._cycle_preview_palette)
        self.btn_label_color.clicked.connect(self._cycle_preview_label_color)
        self.zoom_slider.valueChanged.connect(self._on_zoom_changed)
        self.track_slider.valueChanged.connect(self._on_track_height_changed)
        self.playhead_slider.valueChanged.connect(self._on_playhead_changed)

    def get_video_langs(self) -> tuple:
        src = self.video_lang_src.currentData()
        dst = self.video_lang_dst.currentData()
        return src, dst

    def load_entries(self, entries: List[SRTEntry]) -> None:
        self._suppress_preview_sync = True
        self.table.setRowCount(0)
        for entry in entries:
            self.add_entry(entry)
        self._suppress_preview_sync = False
        self._refresh_row_sizes()
        self._sync_timeline_preview()

    def add_entry(self, entry: Optional[SRTEntry] = None) -> None:
        entry = entry or SRTEntry(start_ms=0, end_ms=1000, text="")
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = [
            ms_to_ts(entry.start_ms),
            ms_to_ts(entry.end_ms),
            entry.text,
            str(entry.pitch),
            f"{entry.speed}",
            str(entry.volume),
            entry.voice,
        ]
        for col, value in enumerate(values):
            item = QTableWidgetItem(value)
            if col in (0, 1, 3, 4, 5, 6):
                item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, col, item)
        self._refresh_row_sizes()
        if not self._suppress_preview_sync:
            self._sync_timeline_preview()

    def remove_selected_rows(self) -> None:
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()}, reverse=True)
        for row in rows:
            self.table.removeRow(row)
        self._sync_timeline_preview()

    def filter_rows(self, query: str) -> None:
        query = query.strip().lower()
        for row in range(self.table.rowCount()):
            text_item = self.table.item(row, 2)
            hay = (text_item.text() if text_item else "").lower()
            self.table.setRowHidden(row, bool(query) and query not in hay)

    def _refresh_row_sizes(self) -> None:
        self.table.resizeRowsToContents()
        for row in range(self.table.rowCount()):
            self.table.setRowHeight(row, max(42, self.table.rowHeight(row)))

    def _entries_for_preview(self) -> List[SRTEntry]:
        entries: List[SRTEntry] = []
        for row in range(self.table.rowCount()):
            start_item = self.table.item(row, 0)
            end_item = self.table.item(row, 1)
            text_item = self.table.item(row, 2)
            if not start_item or not end_item:
                continue
            try:
                start_ms = ts_to_ms(start_item.text())
                end_ms = ts_to_ms(end_item.text())
            except Exception:
                continue
            if end_ms <= start_ms:
                continue
            entries.append(
                SRTEntry(
                    start_ms=start_ms,
                    end_ms=end_ms,
                    text=(text_item.text() if text_item else "").strip(),
                )
            )
        return entries

    def _sync_timeline_preview(self, *_args) -> None:
        if self._suppress_preview_sync or not self._preview_enabled:
            return
        self.timeline_preview.set_entries(self._entries_for_preview())

    def _on_zoom_changed(self, value: int) -> None:
        self.zoom_value.setText(f"ពង្រីក {value} px/s")
        self.timeline_preview.set_zoom_px_per_sec(value)

    def _on_track_height_changed(self, value: int) -> None:
        self.track_value.setText(f"កម្ពស់ {value}")
        self.timeline_preview.set_track_height(value)

    def _on_playhead_changed(self, value: int) -> None:
        self.playhead_value.setText(f"ក្បាលចាក់ {value}%")
        self.timeline_preview.set_playhead_ratio(value / 100.0)

    def _toggle_preview_theme(self) -> None:
        self.timeline_preview.toggle_theme()
        self.btn_theme.setText("រចនាបថ: ងងឹត" if self.timeline_preview.dark_theme else "រចនាបថ: ភ្លឺ")

    def _cycle_preview_palette(self) -> None:
        self.timeline_preview.cycle_palette()

    def _cycle_preview_label_color(self) -> None:
        self.timeline_preview.cycle_label_color()

    def get_entries(self) -> List[SRTEntry]:
        entries: List[SRTEntry] = []
        errors: List[str] = []

        for row in range(self.table.rowCount()):
            def cell(col: int) -> str:
                item = self.table.item(row, col)
                return item.text().strip() if item else ""

            try:
                start_ms = ts_to_ms(cell(0))
                end_ms = ts_to_ms(cell(1))
                if end_ms < start_ms:
                    raise ValueError("ពេលបញ្ចប់ត្រូវតែ >= ពេលចាប់ផ្តើម")
                pitch = int(cell(3) or "0")
                speed = float(cell(4) or "1.0")
                volume = int(cell(5) or "100")
            except Exception as exc:
                errors.append(f"Row {row + 1}: {exc}")
                continue

            entries.append(
                SRTEntry(
                    start_ms=start_ms,
                    end_ms=end_ms,
                    text=cell(2),
                    pitch=pitch,
                    speed=speed,
                    volume=volume,
                    voice=cell(6) or "Default",
                )
            )

        if errors:
            raise ValueError("\n".join(errors[:10]))
        return entries


class KhmerTranslateWorker(QThread):
    progress = pyqtSignal(int, int)
    resultReady = pyqtSignal(dict, int, int, bool)
    failed = pyqtSignal(str)

    def __init__(self, rows_to_text: dict, parent=None):
        super().__init__(parent)
        self.rows_to_text = rows_to_text

    def run(self) -> None:
        try:
            translated_map = {}
            failures = 0
            total = len(self.rows_to_text)
            done = 0

            row_order = list(self.rows_to_text.keys())
            row_to_src = {}
            for row in row_order:
                src = (self.rows_to_text.get(row) or "").strip()
                row_to_src[row] = src

            source_texts = [text for text in row_to_src.values() if text]
            cache = translate_texts_with_google(source_texts, target="km", source="auto", batch_size=22, retries=2)

            for row in row_order:
                if self.isInterruptionRequested():
                    self.resultReady.emit(translated_map, total, failures, True)
                    return

                src = row_to_src.get(row, "")
                if not src:
                    done += 1
                    self.progress.emit(done, total)
                    continue

                translated = cache.get(src)
                if translated is None:
                    failures += 1
                else:
                    translated_map[row] = translated

                done += 1
                self.progress.emit(done, total)

            self.resultReady.emit(translated_map, total, failures, False)
        except ImportError:
            self.failed.emit("ការបកប្រែទៅខ្មែរត្រូវការ 'deep-translator'។ ដំឡើងដោយ: pip install deep-translator")
        except Exception as exc:
            self.failed.emit(str(exc))


class VideoImportWorker(QThread):
    progress = pyqtSignal(str)
    resultReady = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, video_path: Path, src_lang: str, dst_lang: str, parent=None):
        super().__init__(parent)
        self.video_path = video_path
        self.src_lang = src_lang
        self.dst_lang = dst_lang

    @staticmethod
    def _proc_error(prefix: str, proc: subprocess.CompletedProcess) -> RuntimeError:
        stderr_text = (proc.stderr or "").strip()
        stdout_text = (proc.stdout or "").strip()
        details = stderr_text or stdout_text or f"exit code {proc.returncode}"
        lines = [line.strip() for line in details.splitlines() if line.strip()]
        tail = "\n".join(lines[-8:]) if lines else details
        return RuntimeError(f"{prefix}\n\n{tail}")

    def _translate_entries_text(self, entries: List[SRTEntry], target: str) -> None:
        cache = translate_texts_with_google([e.text for e in entries], target=target, source="auto", batch_size=22, retries=2)
        for e in entries:
            src = (e.text or "").strip()
            translated = cache.get(src)
            if isinstance(translated, str) and translated:
                e.text = translated

    @staticmethod
    def _segments_to_entries(segments) -> List[SRTEntry]:
        entries: List[SRTEntry] = []
        for seg in segments:
            try:
                start_ms = max(0, int(float(seg.start) * 1000))
                end_ms = max(start_ms + 1, int(float(seg.end) * 1000))
                text = (getattr(seg, "text", "") or "").strip()
                if not text:
                    continue
                entries.append(SRTEntry(start_ms=start_ms, end_ms=end_ms, text=text))
            except Exception:
                continue
        return entries

    def _transcribe_with_faster_whisper(self, audio_path: Path) -> List[SRTEntry]:
        from faster_whisper import WhisperModel

        cpu_threads = max(1, (os.cpu_count() or 4) - 1)
        model_name = "tiny"
        self.progress.emit("កំពុងបម្លែងសំឡេងជាអត្ថបទដោយ faster-whisper (ល្បឿនលឿន)...")

        model = WhisperModel(
            model_name,
            device="cpu",
            compute_type="int8",
            cpu_threads=cpu_threads,
            num_workers=1,
        )
        segments, _info = model.transcribe(
            str(audio_path),
            language=None if self.src_lang == "auto" else self.src_lang,
            task="transcribe",
            beam_size=1,
            best_of=1,
            condition_on_previous_text=False,
            vad_filter=False,
        )
        return self._segments_to_entries(list(segments))

    def _transcribe_with_whisper_cli(self, whisper_bin: str, audio_path: Path, tmp_dir: Path) -> List[SRTEntry]:
        srt_path = tmp_dir / "audio.srt"
        cpu_threads = max(1, (os.cpu_count() or 4) - 1)
        self.progress.emit("កំពុងបម្លែងវីដេអូជាអត្ថបទដោយ Whisper...")
        whisper_cmd = [
            whisper_bin,
            str(audio_path),
            "--model",
            "tiny",
            "--output_format",
            "srt",
            "--output_dir",
            str(tmp_dir),
            "--task",
            "transcribe",
            "--fp16",
            "False",
            "--threads",
            str(cpu_threads),
        ]
        if self.src_lang and self.src_lang != "auto":
            whisper_cmd += ["--language", self.src_lang]
        proc = subprocess.run(whisper_cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise self._proc_error("Whisper បម្លែងអត្ថបទបរាជ័យ។", proc)

        if not srt_path.exists():
            srt_files = list(tmp_dir.glob("*.srt"))
            if srt_files:
                srt_path = srt_files[0]
        if not srt_path.exists():
            raise RuntimeError("Whisper មិនបានបង្កើតឯកសារ SRT ទេ។")

        content = srt_path.read_text(encoding="utf-8", errors="replace")
        entries = parse_srt(content)
        if not entries:
            raise RuntimeError("មិនអាចបកស្រាយប្លុកចំណងជើងរងពីអត្ថបទដែលបានបម្លែង។")
        return entries

    def run(self) -> None:
        tmp_dir = None
        try:
            ffmpeg_bin = shutil.which("ffmpeg")
            if not ffmpeg_bin:
                raise RuntimeError("រកមិនឃើញ FFmpeg។ សូមដំឡើង FFmpeg និងប្រាកដថា 'ffmpeg' មានក្នុង PATH។")

            whisper_bin = shutil.which("whisper")

            tmp_dir = Path(tempfile.mkdtemp(prefix="video_transcribe_"))
            audio_path = tmp_dir / "audio.wav"

            self.progress.emit("កំពុងដកសំឡេងចេញពីវីដេអូ...")
            extract_cmd = [
                ffmpeg_bin,
                "-y",
                "-i",
                str(self.video_path),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-vn",
                str(audio_path),
            ]
            proc = subprocess.run(extract_cmd, capture_output=True, text=True)
            if proc.returncode != 0 or not audio_path.exists():
                raise self._proc_error("FFmpeg ដកសំឡេងពីវីដេអូបរាជ័យ។", proc)

            if self.isInterruptionRequested():
                raise RuntimeError("បានបោះបង់ការនាំចូលវីដេអូ។")

            # Prefer faster-whisper for much faster CPU transcription; fall back to whisper CLI.
            entries: List[SRTEntry]
            try:
                entries = self._transcribe_with_faster_whisper(audio_path)
                if not entries:
                    raise RuntimeError("faster-whisper មិនបានត្រឡប់ segments មកវិញ។")
            except Exception as fw_exc:
                if not whisper_bin:
                    raise RuntimeError(
                        "faster-whisper បរាជ័យ ហើយរកមិនឃើញ Whisper CLI។\n\n"
                        "សូមដំឡើងមួយក្នុងចំណោម៖\n"
                        "pip install faster-whisper\n"
                        "ឬ\n"
                        "pip install -U openai-whisper\n\n"
                        f"កំហុស faster-whisper: {fw_exc}"
                    )
                self.progress.emit("មិនអាចប្រើ faster-whisper បាន; កំពុងប្តូរទៅ Whisper CLI...")
                entries = self._transcribe_with_whisper_cli(whisper_bin, audio_path, tmp_dir)

            if self.isInterruptionRequested():
                raise RuntimeError("បានបោះបង់ការនាំចូលវីដេអូ។")

            if self.dst_lang and self.dst_lang != "none" and (self.dst_lang != self.src_lang or self.src_lang == "auto"):
                self.progress.emit("កំពុងបកប្រែអត្ថបទដែលបានបម្លែង...")
                try:
                    self._translate_entries_text(entries, self.dst_lang)
                except Exception:
                    raise RuntimeError("បានបង្កើតអត្ថបទរួច ប៉ុន្តែការបកប្រែបរាជ័យ (សូមពិនិត្យ deep-translator/network)។")

            self.resultReady.emit(entries)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if tmp_dir:
                try:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                except Exception:
                    pass


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ឧបករណ៍ចំណងជើងរង និងសំឡេងច្រើនភាសា")
        self.resize(1100, 760)

        self.srt_path: Optional[Path] = None
        self.mp3_path: Optional[Path] = None
        self.loaded_entries: List[SRTEntry] = []
        self.translate_worker: Optional[KhmerTranslateWorker] = None
        self.video_worker: Optional[VideoImportWorker] = None

        central = QWidget()
        self.setCentralWidget(central)

        outer = QVBoxLayout(central)
        outer.setContentsMargins(24, 18, 24, 18)
        outer.setSpacing(14)

        header = QVBoxLayout()
        header.setSpacing(6)
        title = QLabel("បកប្រែភាសា")
        title.setObjectName("HeaderTitle")
        title.setAlignment(Qt.AlignHCenter)

        subtitle = QLabel("ឧបករណ៍ សម្រាប់ផ្ទុក SRT កែសម្រួលជួរ និងនាំចេញ SRT")
        subtitle.setObjectName("HeaderSubtitle")
        subtitle.setAlignment(Qt.AlignHCenter)

        header.addWidget(title)
        header.addWidget(subtitle)
        outer.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll, 1)

        content = QWidget()
        scroll.setWidget(content)

        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(14)
        content_layout.setAlignment(Qt.AlignTop)

        wrapper = QWidget()
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.setSpacing(14)

        top_card = QFrame()
        top_card.setObjectName("Card")
        top_card_layout = QVBoxLayout(top_card)
        top_card_layout.setContentsMargins(16, 14, 16, 14)
        top_card_layout.setSpacing(10)

        top_row = QHBoxLayout()
        left_lbl = QLabel("ស្ថានភាពប្រតិបត្តិការ")
        left_lbl.setObjectName("SectionLabel")
        top_row.addWidget(left_lbl)
        top_row.addStretch(1)

        top_card_layout.addLayout(top_row)

        metrics = QGridLayout()
        metrics.setHorizontalSpacing(12)
        metrics.setVerticalSpacing(12)
        self.m1 = MetricBox("ជួរដែលបានផ្ទុក", "0", progress=0)
        self.m2 = MetricBox("ឯកសាររួចរាល់", "0 / 2", progress=0)
        metrics.addWidget(self.m1, 0, 0)
        metrics.addWidget(self.m2, 0, 1)
        top_card_layout.addLayout(metrics)
        wrapper_layout.addWidget(top_card)

        main_card = QFrame()
        main_card.setObjectName("Card")
        main_layout = QVBoxLayout(main_card)
        main_layout.setContentsMargins(18, 18, 18, 18)
        main_layout.setSpacing(14)

        self.drop = DropZone()
        main_layout.addWidget(self.drop)

        paste_card = QFrame()
        paste_card.setObjectName("InnerCard")
        paste_layout = QVBoxLayout(paste_card)
        paste_layout.setContentsMargins(14, 14, 14, 14)
        paste_layout.setSpacing(8)

        paste_title = QLabel("បិទភ្ជាប់អត្ថបទ SRT")
        paste_title.setObjectName("SectionLabel")
        paste_layout.addWidget(paste_title)

        self.srt_paste = QTextEdit()
        self.srt_paste.setPlaceholderText(
            "paste អត្ថបទ SRT នៅទីនេះ...\n\n"
            "1\n00:00:01,000 --> 00:00:03,000\nសួស្តី\n"
        )
        self.srt_paste.setMinimumHeight(140)
        paste_layout.addWidget(self.srt_paste)

        paste_hint = QLabel("បើមានអត្ថបទនៅទីនេះ ប៊ូតុង 'ផ្ទុក / ចាប់ផ្តើម' នឹងអានពីប្រអប់នេះបានផងដែរ។")
        paste_hint.setObjectName("DropHint")
        paste_hint.setWordWrap(True)
        paste_layout.addWidget(paste_hint)

        main_layout.addWidget(paste_card)

        self.timeline = TimelinePanel()
        main_layout.addWidget(self.timeline)

        wrapper_layout.addWidget(main_card)

        footer = QLabel("រក្សាសិទ្ធិដោយ @Bozz-Pov")
        footer.setObjectName("FooterText")
        footer.setAlignment(Qt.AlignHCenter)
        wrapper_layout.addWidget(footer)

        center_row = QHBoxLayout()
        center_row.addStretch(1)
        wrapper.setMaximumWidth(920)
        center_row.addWidget(wrapper)
        center_row.addStretch(1)
        content_layout.addLayout(center_row)

        self.statusBar().showMessage("រួចរាល់")

        self.drop.btn_pick_srt.clicked.connect(self.pick_srt)
        self.drop.btn_pick_mp3.clicked.connect(self.pick_mp3)
        self.drop.btn_start.clicked.connect(self.load_selected_srt)
        self.drop.filesDropped.connect(self.handle_dropped_files)

        self.timeline.btn_add.clicked.connect(lambda: self.timeline.add_entry())
        self.timeline.btn_remove.clicked.connect(self.timeline.remove_selected_rows)
        self.timeline.btn_translate_kh.clicked.connect(self.translate_rows_to_khmer)
        self.timeline.btn_cancel_translate.clicked.connect(self.cancel_translate_rows)
        self.timeline.btn_audio.clicked.connect(self.render_audio_clips)
        self.timeline.btn_render.clicked.connect(self.export_srt)
        self.timeline.btn_video_import.clicked.connect(self.import_video_to_text)

        self.update_file_labels()
        self.update_metrics()

    def _set_metric(self, metric_box: MetricBox, title: str, value: str, progress: int) -> None:
        title_label = metric_box.findChild(QLabel, "MetricTitle")
        value_label = metric_box.findChild(QLabel, "MetricValue")
        bar = metric_box.findChild(QProgressBar)
        if title_label:
            title_label.setText(title)
        if value_label:
            value_label.setText(value)
        if bar:
            bar.setValue(max(0, min(100, progress)))

    def update_metrics(self) -> None:
        rows = self.timeline.table.rowCount()
        rows_progress = 0 if rows == 0 else min(100, max(5, min(rows, 100)))
        self._set_metric(self.m1, "ជួរដែលបានផ្ទុក", str(rows), rows_progress)

        file_count = int(self.srt_path is not None) + int(self.mp3_path is not None)
        self._set_metric(self.m2, "ឯកសាររួចរាល់", f"{file_count} / 2", int(file_count / 2 * 100))

    def update_file_labels(self) -> None:
        self.drop.set_selected_files(self.srt_path, self.mp3_path)

    def pick_srt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "ជ្រើសឯកសារ SRT", "", "SubRip (*.srt);;All Files (*)")
        if path:
            self.srt_path = Path(path)
            self.update_file_labels()
            self.update_metrics()
            self.statusBar().showMessage(f"បានជ្រើស SRT: {self.srt_path.name}")

    def pick_mp3(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "ជ្រើសឯកសារ MP3", "", "Audio (*.mp3);;All Files (*)")
        if path:
            self.mp3_path = Path(path)
            self.update_file_labels()
            self.update_metrics()
            self.statusBar().showMessage(f"បានជ្រើស MP3: {self.mp3_path.name}")

    def handle_dropped_files(self, paths: list) -> None:
        unsupported = []
        for raw in paths:
            p = Path(raw)
            suffix = p.suffix.lower()
            if suffix == ".srt":
                self.srt_path = p
            elif suffix == ".mp3":
                self.mp3_path = p
            else:
                unsupported.append(p.name)

        self.update_file_labels()
        self.update_metrics()

        msg = "បានភ្ជាប់ឯកសារពីការទម្លាក់"
        if unsupported:
            msg += f" (មិនគាំទ្រ: {', '.join(unsupported)})"
        self.statusBar().showMessage(msg)

    def load_selected_srt(self) -> None:
        pasted_content = self.srt_paste.toPlainText().strip()
        content = ""
        source_label = "ប្រអប់ paste"

        if pasted_content:
            content = pasted_content
        else:
            if not self.srt_path:
                QMessageBox.warning(self, "ខ្វះ SRT", "សូមជ្រើសឯកសារ SRT ឬ paste អត្ថបទ SRT ជាមុនសិន។")
                return
            if not self.srt_path.exists():
                QMessageBox.critical(self, "រកមិនឃើញឯកសារ", f"រកមិនឃើញឯកសារ SRT:\n{self.srt_path}")
                return

            try:
                content = self.srt_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                try:
                    content = self.srt_path.read_text(encoding="utf-8-sig")
                except UnicodeDecodeError:
                    content = self.srt_path.read_text(encoding="cp1252", errors="replace")
            except Exception as exc:
                QMessageBox.critical(self, "កំហុសពេលអានឯកសារ", str(exc))
                return
            source_label = self.srt_path.name

        entries = parse_srt(content)
        if not entries:
            QMessageBox.warning(self, "SRT មិនត្រឹមត្រូវ", "មិនអាចបកស្រាយប្លុកចំណងជើងរងពីឯកសារដែលបានជ្រើស។")
            return

        self.loaded_entries = entries
        self.timeline.load_entries(entries)
        self.update_metrics()
        self.statusBar().showMessage(f"បានផ្ទុក {len(entries)} ជួរចំណងជើងរងពី {source_label}")

    def export_srt(self) -> None:
        if self.timeline.table.rowCount() == 0:
            QMessageBox.warning(self, "គ្មានទិន្នន័យសម្រាប់នាំចេញ", "សូមផ្ទុក ឬបន្ថែមជួរចំណងជើងរងជាមុនសិន។")
            return

        try:
            entries = self.timeline.get_entries()
        except ValueError as exc:
            QMessageBox.critical(self, "កំហុសផ្ទៀងផ្ទាត់ទិន្នន័យ", str(exc))
            return

        default_name = "output_edited.srt"
        if self.srt_path:
            default_name = self.srt_path.with_name(f"{self.srt_path.stem}_edited.srt").name

        out_path_str, _ = QFileDialog.getSaveFileName(self, "នាំចេញ SRT", default_name, "SubRip (*.srt)")
        if not out_path_str:
            return

        out_path = Path(out_path_str)
        try:
            out_path.write_text(build_srt(entries), encoding="utf-8")
            if self.mp3_path:
                manifest_path = out_path.with_suffix(".json")
                manifest = {
                    "srt_source": str(self.srt_path) if self.srt_path else None,
                    "mp3_source": str(self.mp3_path),
                    "exported_srt": str(out_path),
                    "row_count": len(entries),
                    "rows": [
                        {
                            "index": idx + 1,
                            "start": ms_to_ts(e.start_ms),
                            "end": ms_to_ts(e.end_ms),
                            "text": e.text,
                            "pitch": e.pitch,
                            "speed": e.speed,
                            "volume": e.volume,
                            "voice": e.voice,
                        }
                        for idx, e in enumerate(entries)
                    ],
                }
                manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            QMessageBox.critical(self, "នាំចេញបរាជ័យ", str(exc))
            return

        self.statusBar().showMessage(f"បាននាំចេញ SRT: {out_path}")
        QMessageBox.information(
            self,
            "នាំចេញរួចរាល់",
            f"បាននាំចេញ SRT ដោយជោគជ័យទៅ៖\n{out_path}\n\n"
            + ("បានបង្កើតឯកសារ JSON job manifest នៅទីតាំងដូចគ្នាផងដែរ។" if self.mp3_path else ""),
        )

    def render_audio_clips(self) -> None:
        if not self.mp3_path:
            QMessageBox.warning(self, "ខ្វះ MP3", "សូមជ្រើសឯកសារ MP3 ជាមុនសិន។")
            return
        if not self.mp3_path.exists():
            QMessageBox.critical(self, "រកមិនឃើញឯកសារ", f"រកមិនឃើញឯកសារ MP3:\n{self.mp3_path}")
            return
        if self.timeline.table.rowCount() == 0:
            QMessageBox.warning(self, "គ្មានជួរ", "សូមផ្ទុក SRT ឬបន្ថែមជួរមុនពេលបង្កើតឯកសារសំឡេងតូចៗ។")
            return

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            QMessageBox.critical(
                self,
                "រកមិនឃើញ FFmpeg",
                "ត្រូវការ FFmpeg ដើម្បីបង្កើតឯកសារសំឡេងតូចៗ។\nសូមដំឡើង FFmpeg និងប្រាកដថា 'ffmpeg' មានក្នុង PATH។",
            )
            return

        try:
            entries = self.timeline.get_entries()
        except ValueError as exc:
            QMessageBox.critical(self, "កំហុសផ្ទៀងផ្ទាត់ទិន្នន័យ", str(exc))
            return

        base_dir = self.mp3_path.parent if self.mp3_path else Path.cwd()
        default_dir = base_dir / f"{(self.mp3_path.stem if self.mp3_path else 'audio')}_clips"
        out_dir_str = QFileDialog.getExistingDirectory(
            self,
            "ជ្រើសថតសម្រាប់រក្សាទុក clips",
            str(default_dir if default_dir.exists() else base_dir),
        )
        if not out_dir_str:
            return

        out_dir = Path(out_dir_str)
        out_dir.mkdir(parents=True, exist_ok=True)

        failures = []
        rendered = 0
        for idx, entry in enumerate(entries, start=1):
            duration_ms = max(0, entry.end_ms - entry.start_ms)
            if duration_ms <= 0:
                failures.append(f"ជួរ {idx}: រយៈពេលសូន្យ/អវិជ្ជមាន")
                continue

            clip_name = f"{idx:04}_{self._safe_name(entry.text) or 'clip'}.mp3"
            clip_path = out_dir / clip_name
            cmd = [
                ffmpeg_bin,
                "-y",
                "-ss",
                f"{entry.start_ms / 1000:.3f}",
                "-t",
                f"{duration_ms / 1000:.3f}",
                "-i",
                str(self.mp3_path),
                "-vn",
                "-acodec",
                "mp3",
                str(clip_path),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0:
                failures.append(f"ជួរ {idx}: ffmpeg error")
                continue
            rendered += 1

        summary = f"បានបង្កើត clips {rendered}/{len(entries)} ទៅកាន់:\n{out_dir}"
        if failures:
            summary += "\n\nបញ្ហា:\n" + "\n".join(failures[:10])
            if len(failures) > 10:
                summary += f"\n...និង {len(failures) - 10} ទៀត"

        self.statusBar().showMessage(f"បញ្ចប់ការបង្កើតឯកសារសំឡេងតូចៗ: {rendered}/{len(entries)}")
        QMessageBox.information(self, "បង្កើត Audio រួចរាល់", summary)

    def _translate_entries_text(self, entries: List[SRTEntry], target: str) -> int:
        try:
            cache = translate_texts_with_google([e.text for e in entries], target=target, source="auto", batch_size=22, retries=2)
        except Exception:
            QMessageBox.critical(
                self,
                "មិនមានឧបករណ៍បកប្រែ",
                "សូមដំឡើង deep-translator ដើម្បីបកប្រែអត្ថបទ:\n\npip install deep-translator",
            )
            return 0

        changed = 0
        for e in entries:
            src = (e.text or "").strip()
            translated = cache.get(src)
            if isinstance(translated, str) and translated and translated != e.text:
                e.text = translated
                changed += 1
        return changed

    def import_video_to_text(self) -> None:
        if self.video_worker and self.video_worker.isRunning():
            QMessageBox.information(self, "កំពុងនាំចូលវីដេអូ", "ការនាំចូលវីដេអូកំពុងដំណើរការហើយ។")
            return

        video_path_str, _ = QFileDialog.getOpenFileName(
            self,
            "ជ្រើសឯកសារវីដេអូ",
            "",
            "Video Files (*.mp4 *.mkv *.mov *.avi *.webm);;All Files (*)",
        )
        if not video_path_str:
            return

        video_path = Path(video_path_str)
        if not video_path.exists():
            QMessageBox.critical(self, "រកមិនឃើញឯកសារ", f"រកមិនឃើញឯកសារវីដេអូ:\n{video_path}")
            return

        src_lang, dst_lang = self.timeline.get_video_langs()
        if src_lang == "auto":
            QMessageBox.information(
                self,
                "ជ្រើសភាសាដើម",
                "សូមជ្រើសភាសាដើមជាក់លាក់ (មិនមែនស្វ័យប្រវត្តិ) ដើម្បីឲ្យបម្លែងអត្ថបទបានលឿន និងមានស្ថេរភាព។",
            )
            return
        self.statusBar().showMessage("កំពុងចាប់ផ្តើមនាំចូលវីដេអូ...")
        self.timeline.btn_video_import.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)

        self.video_worker = VideoImportWorker(video_path, src_lang, dst_lang, self)
        self.video_worker.progress.connect(self.statusBar().showMessage)
        self.video_worker.resultReady.connect(self._on_video_import_ready)
        self.video_worker.failed.connect(self._on_video_import_failed)
        self.video_worker.finished.connect(self._on_video_import_done)
        self.video_worker.start()

    def _on_video_import_ready(self, entries: list) -> None:
        self.loaded_entries = entries
        self.timeline.load_entries(entries)
        self.update_metrics()
        self.statusBar().showMessage(f"បាននាំចូលអត្ថបទពីវីដេអូ: {len(entries)} ជួរ")
        QMessageBox.information(self, "នាំចូលវីដេអូរួចរាល់", f"បាននាំចូលអត្ថបទរួចរាល់។ ចំនួនជួរ: {len(entries)}")

    def _on_video_import_failed(self, error_text: str) -> None:
        self.statusBar().showMessage("នាំចូលវីដេអូបរាជ័យ")
        QMessageBox.critical(self, "នាំចូលវីដេអូបរាជ័យ", error_text)

    def _on_video_import_done(self) -> None:
        self.timeline.btn_video_import.setEnabled(True)
        QApplication.restoreOverrideCursor()
        self.video_worker = None

    def translate_rows_to_khmer(self) -> None:
        if self.timeline.table.rowCount() == 0:
            QMessageBox.warning(self, "គ្មានជួរ", "សូមផ្ទុក SRT ឬបន្ថែមជួរមុនពេលបកប្រែ។")
            return
        if self.translate_worker and self.translate_worker.isRunning():
            QMessageBox.information(self, "កំពុងបកប្រែ", "ការបកប្រែទៅខ្មែរកំពុងដំណើរការហើយ។")
            return

        selected_rows = sorted({idx.row() for idx in self.timeline.table.selectionModel().selectedRows()})
        target_rows = selected_rows if selected_rows else list(range(self.timeline.table.rowCount()))

        rows_to_text = {}
        for row in target_rows:
            item = self.timeline.table.item(row, 2)
            if item is None:
                continue
            original = item.text().strip()
            if original:
                rows_to_text[row] = original

        if not rows_to_text:
            QMessageBox.information(self, "គ្មានអត្ថបទ", "រកមិនឃើញអត្ថបទចំណងជើងរងក្នុងជួរគោលដៅ។")
            return

        self._set_translate_ui_busy(True, len(rows_to_text))

        self.translate_worker = KhmerTranslateWorker(rows_to_text, self)
        self.translate_worker.progress.connect(self._on_translate_progress)
        self.translate_worker.resultReady.connect(
            lambda translated_map, total, failures, cancelled: self._on_translate_finished(
                translated_map, total, failures, bool(selected_rows), cancelled
            )
        )
        self.translate_worker.failed.connect(self._on_translate_failed)
        self.translate_worker.finished.connect(self._on_translate_thread_done)
        self.translate_worker.start()

    def cancel_translate_rows(self) -> None:
        if self.translate_worker and self.translate_worker.isRunning():
            self.translate_worker.requestInterruption()
            self.statusBar().showMessage("កំពុងបោះបង់ការបកប្រែទៅខ្មែរ...")

    def _on_translate_progress(self, done: int, total: int) -> None:
        self.statusBar().showMessage(f"កំពុងបកប្រែទៅខ្មែរ... {done}/{total}")

    def _on_translate_finished(
        self, translated_map: dict, total: int, failures: int, selected_only: bool, cancelled: bool
    ) -> None:
        translated_count = 0
        self.timeline._suppress_preview_sync = True
        try:
            for row, text in translated_map.items():
                item = self.timeline.table.item(row, 2)
                if item is not None:
                    item.setText(text)
                    translated_count += 1
        finally:
            self.timeline._suppress_preview_sync = False
            self.timeline._sync_timeline_preview()
        self.timeline._refresh_row_sizes()

        if cancelled:
            msg = f"បានបោះបង់ការបកប្រែ។ បានអនុវត្ត {translated_count}/{total} ជួរដែលបញ្ចប់។"
        else:
            msg = f"បានបកប្រែទៅខ្មែរ {translated_count}/{total} ជួរ។"
        if selected_only:
            msg += " (តែជួរដែលបានជ្រើស)"
        if failures:
            msg += f"\n\nជួរដែលបរាជ័យ: {failures}"

        state = "បានបោះបង់" if cancelled else "បានបញ្ចប់"
        self.statusBar().showMessage(f"បកប្រែទៅខ្មែរ {state}: {translated_count}/{total}")
        QMessageBox.information(self, "បកប្រែទៅខ្មែរ", msg)

    def _on_translate_failed(self, error_text: str) -> None:
        self.statusBar().showMessage("បកប្រែទៅខ្មែរបរាជ័យ")
        QMessageBox.critical(self, "បកប្រែទៅខ្មែរ", error_text)

    def _on_translate_thread_done(self) -> None:
        self._set_translate_ui_busy(False)
        self.translate_worker = None

    def _set_translate_ui_busy(self, busy: bool, total: int = 0) -> None:
        self.timeline.btn_translate_kh.setEnabled(not busy)
        self.timeline.btn_cancel_translate.setEnabled(busy)
        if busy:
            self.statusBar().showMessage(f"កំពុងបកប្រែទៅខ្មែរ... 0/{total}")
            QApplication.setOverrideCursor(Qt.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()

    def reset_editor(self) -> None:
        self.srt_path = None
        self.mp3_path = None
        self.loaded_entries = []
        self.timeline.table.setRowCount(0)
        self.timeline.search.clear()
        self.srt_paste.clear()
        self.update_file_labels()
        self.update_metrics()
        self.statusBar().showMessage("បានកំណត់ឡើងវិញ")

    def _safe_name(self, text: str, max_len: int = 40) -> str:
        cleaned = re.sub(r"\s+", " ", text.strip())
        cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", cleaned)
        cleaned = cleaned.replace(".", "_")
        return cleaned[:max_len].strip(" _")


def main():
    app = QApplication(sys.argv)
    available = set(QFontDatabase().families())
    preferred = [
        "Khmer OS Battambang",
        "Noto Sans Khmer UI",
        "Noto Sans Khmer",
        "Leelawadee UI",
        "Khmer OS Siemreap",
        "Segoe UI Variable Text",
        "Segoe UI",
    ]
    for family in preferred:
        if family in available:
            app_font = QFont(family, 12)
            app.setFont(app_font)
            break
    app.setStyleSheet(APP_QSS)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
