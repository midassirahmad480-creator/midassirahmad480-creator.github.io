"""Auto-update the portfolio's project list.

Runs on GitHub Actions whenever something is pushed. For every new video in
work/ it: converts it to a web-friendly MP4 (720p), makes a 4:5 thumbnail,
reads its length and asks an AI model (GitHub Models, free with the repo's
token) for a title, category and one-line description. Entries whose video
was deleted are removed. Newest projects come first.
"""
import base64, json, os, re, subprocess, urllib.request

WORK = "work"
LIST = "projects.json"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
CATEGORIES = ["Cinematic", "Reels", "Motion Graphics", "Promos"]


def run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def probe(path):
    r = run("ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,codec_name:format=duration",
            "-of", "json", path)
    j = json.loads(r.stdout or "{}")
    st = (j.get("streams") or [{}])[0]
    return (float(j.get("format", {}).get("duration", 0) or 0),
            int(st.get("width", 0)), int(st.get("height", 0)), st.get("codec_name", ""))


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "video"


def to_web_mp4(src, dst):
    vf = "scale='if(gt(iw,ih),min(1280,iw),-2)':'if(gt(iw,ih),-2,min(1280,ih))'"
    run("ffmpeg", "-v", "error", "-y", "-i", src, "-vf", vf, "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", "-c:a", "aac", "-b:a", "96k", dst)


def poster(video, dur, out):
    t = max(0.5, dur * 0.35)
    vf = \
         "scale=800:1000:force_original_aspect_ratio=increase,crop=800:1000"
    run("ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", video,
        "-frames:v", "1", "-vf", vf, "-q:v", "4", out)


def strip(video, dur, out):
    """Three frames side by side, for the AI to look at."""
    parts = []
    for i, f in enumerate((0.2, 0.5, 0.8)):
        p = f"/tmp/fr{i}.jpg"
        run("ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.3, dur*f):.2f}", "-i", video,
            "-frames:v", "1", "-vf", "scale=-2:360", p)
        parts.append(p)
    run("ffmpeg", "-v", "error", "-y", "-i", parts[0], "-i", parts[1], "-i", parts[2],
        "-filter_complex", "[0][1][2]hstack=inputs=3", out)


def ask_ai(image_path, fallback_title, vertical):
    token = os.environ.get("GITHUB_TOKEN")
    default = {"t": fallback_title, "y": "Reels" if vertical else "Cinematic",
               "d": "Edited by Mudassir Khan"}
    if not token or not os.path.exists(image_path):
        return default
    b64 = base64.b64encode(open(image_path, "rb").read()).decode()
    prompt = ("These are 3 frames from a video edited by a video editor for his portfolio. "
              "Reply with JSON only: {\"title\": short catchy title (2-5 words, no file names, no numbers), "
              f"\"category\": one of {CATEGORIES}, "
              "\"description\": one line under 70 characters about the edit style}. "
              "Use Reels for vertical social videos, Cinematic for story/cinematic edits, "
              "Motion Graphics for animated text/UI, Promos for ads, intros and talking-head promos.")
    body = {"model": "openai/gpt-4o-mini", "temperature": 0.4,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}}]}]}
    req = urllib.request.Request("https://models.github.ai/inference/chat/completions",
                                 data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            txt = json.load(r)["choices"][0]["message"]["content"]
        j = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
        cat = j.get("category") if j.get("category") in CATEGORIES else default["y"]
        return {"t": j.get("title") or fallback_title, "y": cat,
                "d": (j.get("description") or default["d"])[:90]}
    except Exception as e:  # AI is optional; never fail the build for it
        print("AI title skipped:", e)
        return default


def main():
    items = json.load(open(LIST)) if os.path.exists(LIST) else []
    known = {p["f"] for p in items}
    new = []
    for name in sorted(os.listdir(WORK)):
        base, ext = os.path.splitext(name)
        if ext.lower() not in VIDEO_EXT:
            continue
        src = os.path.join(WORK, name)
        if ext.lower() == ".mp4" and base in known:
            continue
        f = slug(base)
        while f in known and not (ext.lower() == ".mp4" and f == base):
            f += "-1"
        dst = os.path.join(WORK, f + ".mp4")
        dur, w, h, codec = probe(src)
        size = os.path.getsize(src)
        if ext.lower() != ".mp4" or codec != "h264" or size > 15_000_000 or f != base:
            tmp = dst + ".tmp.mp4"
            to_web_mp4(src, tmp)
            os.remove(src)
            os.replace(tmp, dst)
            dur, w, h, codec = probe(dst)
        poster(dst, dur, os.path.join(WORK, f + ".jpg"))
        strip(dst, dur, "/tmp/strip.jpg")
        nice = re.sub(r"[-_]+", " ", base).strip().title()
        if re.fullmatch(r"[\d\s]*(Vid|Img|Video)?[\d\s]*", nice or ""):
            nice = "New Edit"
        info = ask_ai("/tmp/strip.jpg", nice, h >= w)
        m = int(round(dur))
        new.append({"f": f, "t": info["t"], "y": info["y"], "d": info["d"],
                    "w": 1 if w > h else 0, "m": f"{m // 60}:{m % 60:02d}"})
        known.add(f)
        print("added", f, info)
    items = new + items
    items = [p for p in items if os.path.exists(os.path.join(WORK, p["f"] + ".mp4"))]
    for p in items:  # thumbnail missing? make one
        jp = os.path.join(WORK, p["f"] + ".jpg")
        if not os.path.exists(jp):
            vp = os.path.join(WORK, p["f"] + ".mp4")
            poster(vp, probe(vp)[0], jp)
    json.dump(items, open(LIST, "w"), indent=1, ensure_ascii=False)
    print(len(items), "projects")


if __name__ == "__main__":
    main()
