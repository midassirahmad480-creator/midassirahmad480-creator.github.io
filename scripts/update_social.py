"""Keep the portfolio's YouTube, TikTok and GitHub sections up to date.

Runs inside GitHub Actions (every hour and on every push).
- YouTube: latest 4 videos/Shorts from the channel's public RSS feed.
- TikTok: latest 4 videos from the public profile page (best effort; if
  TikTok blocks the request, the videos already on the site are kept).
- GitHub: any new public repo is added at the top of the projects list.
Nothing is changed when a source can't be read.
"""
import json
import os
import re
import urllib.request

INDEX = "index.html"
USER = "midassirahmad480-creator"
YT_CHANNEL = "UCcBDQTH6ggL6M1uR89G10PA"
TIKTOK = "123mudassir2"
COUNT = 4
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def get(url, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
    h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def youtube_ids():
    xml = get("https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_CHANNEL)
    return re.findall(r"<yt:videoId>([\w-]{11})</yt:videoId>", xml)[:COUNT]


def tiktok_ids():
    html = get("https://www.tiktok.com/@" + TIKTOK)
    ids = []
    for v in re.findall(r"/@%s/video/(\d{15,20})" % re.escape(TIKTOK), html) + \
            re.findall(r'"itemList":\[([^\]]*)\]', html):
        for i in re.findall(r"\d{15,20}", v):
            if i not in ids:
                ids.append(i)
    # TikTok ids grow with time, so the biggest ids are the newest uploads
    ids.sort(key=int, reverse=True)
    return ids[:COUNT]


def replace_row(t, heading, make):
    """Rebuild the row of iframes that follows <h3>heading</h3>."""
    i = t.find("<h3>%s</h3>" % heading)
    if i < 0:
        return t, False
    a = t.find('<div class="sr">', i)
    b = t.find("</div>", a)
    if a < 0 or b < 0:
        return t, False
    new = '<div class="sr">' + make + "</div>"
    if t[a:b + 6] == new:
        return t, False
    return t[:a] + new + t[b + 6:], True


def yt_frame(v):
    return ('<iframe class="" src="https://www.youtube-nocookie.com/embed/%s" '
            'title="YouTube Short by Mudassir Khan" loading="lazy" allow="autoplay; '
            'encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>' % v)


def tt_frame(v):
    return ('<iframe class="" src="https://www.tiktok.com/player/v1/%s?rel=0" '
            'title="TikTok video by Mudassir Khan" loading="lazy" allow="autoplay; '
            'encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>' % v)


def category(name, desc):
    s = (name + " " + (desc or "")).lower()
    if "regression" in s:
        return "Regression"
    if any(k in s for k in ("classif", "svm", "decision tree", "prediction")):
        return "Classification"
    if any(k in s for k in ("data", "analysis", "eda", "dataset")):
        return "Data analysis"
    if any(k in s for k in ("app", "android", "mobile")):
        return "App"
    return "Web & Portfolio"


def nice(name):
    n = re.sub(r"[-_.]+", " ", name).strip()
    return n[:1].upper() + n[1:] if n else name


def github_new(t):
    m = re.search(r"const pj=(\[.*?\]);\n", t, re.S)
    if not m:
        return t, False
    pj = json.loads(m.group(1))
    have = {p[3].lower() for p in pj}
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    repos = json.loads(get("https://api.github.com/users/%s/repos?per_page=100&sort=created&direction=desc" % USER, headers))
    skip = {USER.lower() + ".github.io"}
    new = []
    for r in repos:
        n = r["name"]
        if n.lower() in have or n.lower() in skip or r.get("fork") or r.get("private"):
            continue
        d = (r.get("description") or "New project on GitHub.").strip()
        new.append([nice(n), category(n, d), d, n])
    if not new:
        return t, False
    pj = new + pj
    out = "const pj=" + json.dumps(pj, ensure_ascii=False, separators=(",", ":")) + ";\n"
    print("new repos:", [p[3] for p in new])
    return t[:m.start()] + out + t[m.end():], True


def main():
    t = open(INDEX, encoding="utf-8").read()
    changed = False
    for name, fn, frame in (("YouTube", youtube_ids, yt_frame),):  # TikTok + Instagram use live profile embeds
        try:
            ids = fn()
            print(name, ids)
            if len(ids) >= 2:
                t, c = replace_row(t, name, "".join(frame(i) for i in ids))
                changed |= c
        except Exception as e:  # keep what's on the site
            print(name, "skipped:", e)
    try:
        t, c = github_new(t)
        changed |= c
    except Exception as e:
        print("GitHub skipped:", e)
    if changed:
        open(INDEX, "w", encoding="utf-8").write(t)
        print("index.html updated")
    else:
        print("no changes")


if __name__ == "__main__":
    main()
