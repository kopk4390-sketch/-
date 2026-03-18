from io import BytesIO

from flask import Flask, Response, render_template, request

from subtitle_core import parse_srt, translate_srt_text

app = Flask(__name__)

LANGUAGE_OPTIONS = [
    ("km", "Khmer"),
    ("en", "English"),
    ("th", "Thai"),
    ("zh-CN", "Chinese"),
    ("ja", "Japanese"),
    ("ko", "Korean"),
]


def _read_uploaded_text() -> str:
    uploaded = request.files.get("srt_file")
    if not uploaded or not uploaded.filename:
        return ""
    raw = uploaded.read()
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


@app.get("/")
def index():
    return render_template(
        "index.html",
        language_options=LANGUAGE_OPTIONS,
        source_text="",
        result_text="",
        error="",
        info="",
        selected_target="km",
        row_count=0,
        uploaded_name="មិនទាន់ជ្រើស",
    )


@app.post("/")
def process():
    action = request.form.get("action", "preview")
    source_text = (request.form.get("srt_text") or "").strip()
    uploaded_text = _read_uploaded_text().strip()
    if uploaded_text:
        source_text = uploaded_text

    target = request.form.get("target_lang", "km")
    result_text = ""
    error = ""
    info = ""
    row_count = 0
    uploaded_name = request.files.get("srt_file").filename if request.files.get("srt_file") and request.files.get("srt_file").filename else "មិនទាន់ជ្រើស"

    if not source_text:
        error = "សូម paste អត្ថបទ SRT ឬ upload ឯកសារ .srt ជាមុនសិន។"
    else:
        try:
            entries = parse_srt(source_text)
            if not entries:
                raise ValueError("អត្ថបទនេះមិនទាន់មើលទៅដូចជា SRT ត្រឹមត្រូវទេ។")
            row_count = len(entries)

            if action == "translate":
                result_text, changed = translate_srt_text(source_text, target=target, source="auto")
                info = f"បានបកប្រែ {changed}/{len(entries)} ជួរចំណងជើងរង។"
            else:
                result_text = source_text
                info = f"បានផ្ទុក {len(entries)} ជួរចំណងជើងរង។"
        except Exception as exc:
            error = str(exc)

    return render_template(
        "index.html",
        language_options=LANGUAGE_OPTIONS,
        source_text=source_text,
        result_text=result_text,
        error=error,
        info=info,
        selected_target=target,
        row_count=row_count,
        uploaded_name=uploaded_name,
    )


@app.post("/download")
def download():
    result_text = (request.form.get("result_text") or "").strip()
    if not result_text:
        return Response("No translated SRT available.", status=400)

    return Response(
        BytesIO(result_text.encode("utf-8")).getvalue(),
        mimetype="application/x-subrip",
        headers={"Content-Disposition": "attachment; filename=translated_output.srt"},
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
