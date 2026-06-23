# -*- coding: utf-8 -*-
"""
FreeDL - موقع تحميل فيديوهات مجاني (كل المنصات عبر yt-dlp)
- لا يحتفظ بأي ملفات على السيرفر: يُحذف الملف فورًا بعد إرساله للمستخدم
- سقف حجم: 50MB لكل تحميل (لتوفير مساحة وسرعة السيرفر)
"""

import os
import re
import io
import glob
import uuid
import time
import threading

from flask import Flask, request, jsonify, send_file
import yt_dlp

app = Flask(__name__)

TEMP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temp_downloads")
os.makedirs(TEMP_DIR, exist_ok=True)

MAX_SIZE_MB = 50
MAX_SIZE_BYTES = MAX_SIZE_MB * 1024 * 1024

# صيغ الجودة المختلفة، كل واحدة محدودة بسقف الحجم
FORMAT_MAP = {
    "best": f"bv*[filesize<={MAX_SIZE_MB}M]+ba[filesize<=15M]/b[filesize<={MAX_SIZE_MB}M]/best",
    "720p": f"bv*[height<=720][filesize<={MAX_SIZE_MB}M]+ba[filesize<=15M]/b[height<=720][filesize<={MAX_SIZE_MB}M]/best[height<=720]",
    "480p": f"bv*[height<=480][filesize<={MAX_SIZE_MB}M]+ba[filesize<=15M]/b[height<=480][filesize<={MAX_SIZE_MB}M]/best[height<=480]",
    "360p": f"bv*[height<=360][filesize<={MAX_SIZE_MB}M]+ba[filesize<=15M]/b[height<=360][filesize<={MAX_SIZE_MB}M]/best[height<=360]",
    "audio": f"bestaudio[filesize<={MAX_SIZE_MB}M]/bestaudio",
}


def cleanup_old_files():
    """حذف أي ملفات قديمة عالقة في مجلد temp (احتياطي لو حصل خطأ سابق)"""
    try:
        now = time.time()
        for f in glob.glob(os.path.join(TEMP_DIR, "*")):
            if os.path.isfile(f) and now - os.path.getmtime(f) > 3600:
                os.remove(f)
    except Exception:
        pass


def safe_filename(name):
    name = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return name[:60] if name else "video"


HTML_PAGE = """
<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=yes">
<title>FreeDL - تحميل فيديو مجاني</title>
<style>
    body { font-family: sans-serif; background: #E0F2FE; text-align: center; padding: 20px; margin: 0; }
    .box { background: white; border-radius: 30px; padding: 30px; max-width: 420px; margin: auto; box-shadow: 0 8px 20px rgba(0,0,0,0.2); }
    h2 { color: #1a1a2e; margin-top: 0; }
    input[type=text] { width: 100%; padding: 14px; margin: 15px 0 10px; border-radius: 20px; border: 2px solid #ddd; font-size: 16px; box-sizing: border-box; }
    select { width: 100%; padding: 12px; margin: 10px 0; border-radius: 20px; border: 2px solid #ddd; font-size: 16px; background: white; }
    button { width: 100%; padding: 14px; margin: 10px 0; border-radius: 50px; border: none; font-size: 18px; font-weight: bold; cursor: pointer; background: #3B82F6; color: white; }
    button:hover { background: #2563EB; }
    button:disabled { background: #93C5FD; cursor: not-allowed; }
    .preview { display: none; margin-top: 15px; text-align: right; }
    .preview img { width: 100%; border-radius: 15px; }
    .preview h3 { font-size: 15px; color: #1a1a2e; margin: 10px 0 4px; }
    .preview p { font-size: 13px; color: #666; margin: 2px 0; }
    .status { font-size: 14px; color: #2563EB; margin: 8px 0; min-height: 18px; }
    .error { color: #DC2626; font-size: 14px; margin: 8px 0; }
    .note { font-size: 12px; color: #888; margin-top: 18px; line-height: 1.6; }
</style>
</head>
<body>
<div class="box">
    <h2>⬇️ FreeDL</h2>
    <p style="color:#666; font-size:14px; margin-top:0;">ألصق رابط الفيديو من أي موقع</p>
    <input type="text" id="url" placeholder="https://...">
    <button id="fetchBtn" onclick="fetchInfo()">🔍 جلب المعلومات</button>

    <div class="preview" id="preview">
        <img id="thumb" src="" alt="">
        <h3 id="title"></h3>
        <p id="meta"></p>
        <select id="quality">
            <option value="best">🔥 أفضل جودة (حتى 50MB)</option>
            <option value="720p">⭐ 720p</option>
            <option value="480p">📺 480p</option>
            <option value="360p">📱 360p</option>
            <option value="audio">🎵 صوت فقط (MP3)</option>
        </select>
        <button id="downloadBtn" onclick="downloadFile()">⬇️ تحميل</button>
    </div>

    <div class="status" id="status"></div>
    <div class="error" id="error"></div>

    <div class="note">
        🌍 يدعم يوتيوب، تيك توك، انستجرام، تويتر/X، فيسبوك وغيرها (لا يدعم منصات مدفوعة محمية مثل نتفلكس)<br>
        📦 الحد الأقصى لحجم الملف 50MB لكل تحميل<br>
        🔒 يتم حذف الملف من السيرفر فورًا بعد إرساله لك
    </div>
</div>

<script>
let currentUrl = "";

async function fetchInfo() {
    const url = document.getElementById('url').value.trim();
    const statusEl = document.getElementById('status');
    const errorEl = document.getElementById('error');
    const preview = document.getElementById('preview');
    errorEl.textContent = "";
    preview.style.display = "none";

    if (!url) { errorEl.textContent = "أدخل رابط الفيديو أولاً"; return; }

    statusEl.textContent = "جارٍ جلب المعلومات...";
    document.getElementById('fetchBtn').disabled = true;

    try {
        const resp = await fetch('/api/info?url=' + encodeURIComponent(url));
        const data = await resp.json();
        if (!resp.ok) {
            errorEl.textContent = data.error || "تعذر جلب المعلومات";
            statusEl.textContent = "";
            return;
        }
        currentUrl = url;
        document.getElementById('thumb').src = data.thumbnail || "";
        document.getElementById('title').textContent = data.title || "فيديو";
        document.getElementById('meta').textContent =
            (data.uploader ? "👤 " + data.uploader + "  " : "") + (data.duration ? "⏱ " + data.duration : "");
        preview.style.display = "block";
        statusEl.textContent = "";
    } catch (e) {
        errorEl.textContent = "حدث خطأ، تحقق من الرابط وحاول مجددًا";
        statusEl.textContent = "";
    } finally {
        document.getElementById('fetchBtn').disabled = false;
    }
}

async function downloadFile() {
    const quality = document.getElementById('quality').value;
    const statusEl = document.getElementById('status');
    const errorEl = document.getElementById('error');
    const btn = document.getElementById('downloadBtn');
    errorEl.textContent = "";
    statusEl.textContent = "جارٍ التحميل من المصدر... قد يستغرق دقيقة بحسب حجم الفيديو";
    btn.disabled = true;

    try {
        const resp = await fetch('/api/download?url=' + encodeURIComponent(currentUrl) + '&quality=' + quality);
        if (!resp.ok) {
            const data = await resp.json();
            errorEl.textContent = data.error || "فشل التحميل";
            statusEl.textContent = "";
            return;
        }
        const blob = await resp.blob();
        const disposition = resp.headers.get('Content-Disposition') || "";
        let filename = "video";
        const match = disposition.match(/filename="?([^"]+)"?/);
        if (match) filename = match[1];

        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        statusEl.textContent = "✅ تم التحميل بنجاح";
    } catch (e) {
        errorEl.textContent = "حدث خطأ أثناء التحميل";
        statusEl.textContent = "";
    } finally {
        btn.disabled = false;
    }
}
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return HTML_PAGE


@app.route("/api/info")
def api_info():
    url = request.args.get("url", "").strip()
    if not url:
        return jsonify({"error": "الرابط مطلوب"}), 400

    ydl_opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        return jsonify({
            "title": info.get("title", "فيديو"),
            "thumbnail": info.get("thumbnail", ""),
            "duration": info.get("duration_string", ""),
            "uploader": info.get("uploader", ""),
        })
    except Exception:
        return jsonify({"error": "تعذر جلب معلومات هذا الرابط، تحقق منه أو جرّب رابطًا آخر"}), 400


@app.route("/api/download")
def api_download():
    cleanup_old_files()

    url = request.args.get("url", "").strip()
    quality = request.args.get("quality", "best")
    if not url:
        return jsonify({"error": "الرابط مطلوب"}), 400
    if quality not in FORMAT_MAP:
        quality = "best"

    request_id = uuid.uuid4().hex
    outtmpl = os.path.join(TEMP_DIR, f"{request_id}.%(ext)s")

    ydl_opts = {
        "format": FORMAT_MAP[quality],
        "outtmpl": outtmpl,
        "max_filesize": MAX_SIZE_BYTES,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "retries": 5,
    }

    if quality == "audio":
        ydl_opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
    else:
        ydl_opts["merge_output_format"] = "mp4"

    filepath = None
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)

        matches = [m for m in glob.glob(os.path.join(TEMP_DIR, f"{request_id}.*")) if not m.endswith(".part")]
        if not matches:
            return jsonify({"error": "فشل التحميل، حاول مرة أخرى"}), 500

        filepath = matches[0]
        size = os.path.getsize(filepath)
        if size > MAX_SIZE_BYTES:
            return jsonify({"error": f"حجم الملف بهذه الجودة أكبر من {MAX_SIZE_MB}MB، جرّب جودة أقل"}), 400

        title = safe_filename(info.get("title", "video"))
        ext = os.path.splitext(filepath)[1]
        download_name = f"{title}{ext}"

        with open(filepath, "rb") as f:
            data = f.read()

        return send_file(
            io.BytesIO(data),
            as_attachment=True,
            download_name=download_name,
            mimetype="application/octet-stream",
        )

    except yt_dlp.utils.DownloadError:
        return jsonify({"error": f"تعذر التحميل: الرابط غير صالح، أو حجم الفيديو أكبر من {MAX_SIZE_MB}MB بهذه الجودة"}), 400
    except Exception:
        return jsonify({"error": "حدث خطأ غير متوقع، حاول مرة أخرى"}), 500
    finally:
        # حذف الملف من السيرفر فورًا، نجح التحميل أو فشل
        if filepath and os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception:
                pass


if __name__ == "__main__":
    cleanup_old_files()
    app.run(host="0.0.0.0", port=8000)
