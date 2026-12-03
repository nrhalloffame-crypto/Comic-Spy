# Vendored from ameresabah21-dot/youtube-video-skills (scriptforge/yt_research.py), used with the developer's permission (owner, 2026-12-02).
# yt_research.py - free YouTube research for ScriptForge (no API key, no account). Stdlib only.
# Method (from DrKain/scrape-youtube, MIT, rebuilt for Shorts): one GET of youtube.com/results with a filter, read ytInitialData.
# Polite by design: 1 search request, plus 1 RSS request per channel only when --outliers is given (max 8). Personal research only.
# YouTube answers in two layouts (videoRenderer rows, or a Shorts shelf of shortsLockupViewModel with no channel), and after
# about 15 searches in a few minutes it serves empty pages. Keep it to a few searches per script, never a loop.
#
#   python yt_research.py "why do we get goosebumps"                      # Shorts uploaded this month (default)
#   python yt_research.py "goosebumps" --when year --kind shorts            # when: week | month | year | all
#   python yt_research.py "goosebumps" --title "Goosebumps Are Your Body Trying to Fluff Up Fur"
#   python yt_research.py "goosebumps" --outliers 5                         # views vs each channel's own recent median
#   python yt_research.py "black hole" --kind videos --when all             # long videos instead of Shorts
#   python yt_research.py "goosebumps" --when all --popular                 # the biggest winners first
#
# Prints: the results (views, age, length, channel), a summary (median, top, how many beat 10K), the most common
# title opening, and with --title how close our title is to theirs. --json writes everything for later.
import argparse, json, re, statistics, sys, time, urllib.parse, urllib.request
from difflib import SequenceMatcher

SP = {  # YouTube's search filter codes, read from the page's own filter menu 2026-12-01 ("year" for Shorts often comes back empty: YouTube's doing)
    ("shorts", "all"): "EgIQCQ%253D%253D", ("shorts", "week"): "EgQIAxAJ", ("shorts", "month"): "EgQIBBAJ", ("shorts", "year"): "EgQIBRAJ",
    ("videos", "all"): "EgIQAQ%253D%253D", ("videos", "week"): "EgQIAxAB", ("videos", "month"): "EgQIBBAB", ("videos", "year"): "EgQIBRAB",
}
POPULAR = {("shorts", "all"): "CAMSAhAJ", ("shorts", "week"): "CAMSBAgDEAk%253D", ("shorts", "month"): "CAMSBAgEEAk%253D", ("shorts", "year"): "CAMSBAgFEAk%253D",
           ("videos", "all"): "CAMSAhAB", ("videos", "week"): "CAMSBAgDEAE%253D", ("videos", "month"): "CAMSBAgEEAE%253D", ("videos", "year"): "CAMSBAgFEAE%253D"}  # sort by view count
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120", "Accept-Language": "en-US", "Cookie": "CONSENT=YES+1; SOCS=CAI"}

def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=HDR), timeout=25).read().decode("utf-8", "replace")

def walk(o, key, acc):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key: acc.append(v)
            walk(v, key, acc)
    elif isinstance(o, list):
        for x in o: walk(x, key, acc)
    return acc

def views(s):
    s = (s or "").lower().replace(",", "")
    if not s or s.startswith("no "): return 0
    m = re.match(r"([\d.]+)\s*([kmb]?)", s)
    return int(float(m.group(1)) * {"": 1, "k": 1e3, "m": 1e6, "b": 1e9}[m.group(2)]) if m else 0

def days(s):
    m = re.search(r"(\d+)\s*(second|minute|hour|day|d\b|week|w\b|month|mo\b|year|y\b)", (s or "").lower())
    if not m: return None
    n, u = int(m.group(1)), m.group(2)
    return n * (365 if u[0] == "y" else 30 if u.startswith("mo") else 7 if u[0] == "w" else 1 if u[0] == "d" else 0)

def search(q, kind, when, popular=False):
    url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": q}) + "&sp=" + (POPULAR if popular else SP)[(kind, when)]
    html = get(url)
    data = json.loads(html.split("var ytInitialData = ", 1)[1].split(";</script>", 1)[0])
    out, seen = [], set()
    for v in walk(data, "videoRenderer", []):
        vid = v.get("videoId")
        if not vid or vid in seen or "lengthText" not in v: continue  # no length = live stream
        seen.add(vid); own = v.get("ownerText", {}).get("runs", [{}])[0]
        out.append({"id": vid, "title": "".join(r["text"] for r in v["title"]["runs"]),
                    "views": views(v.get("viewCountText", {}).get("simpleText")), "age": v.get("publishedTimeText", {}).get("simpleText", ""),
                    "length": v["lengthText"]["simpleText"], "channel": own.get("text", ""),
                    "channel_id": own.get("navigationEndpoint", {}).get("browseEndpoint", {}).get("browseId", "")})
    for s in walk(data, "shortsLockupViewModel", []):  # some searches only return a Shorts shelf: title + views, no channel or age
        vid = s.get("onTap", {}).get("innertubeCommand", {}).get("reelWatchEndpoint", {}).get("videoId")
        m = re.match(r"(.*), ([\d.,]+(?: thousand| million| billion|K|M|B)?|No) views?(?:, (.+?))? - play Short$", s.get("accessibilityText", ""))
        if not vid or vid in seen or not m: continue
        seen.add(vid); n = m.group(2).replace(" thousand", "K").replace(" million", "M").replace(" billion", "B")
        out.append({"id": vid, "title": m.group(1), "views": views(n), "age": m.group(3) or "?", "length": "short", "channel": "?", "channel_id": ""})
    return out

def channel_median(cid):  # median views of the channel's last 15 uploads (RSS), excluding the newest 2 days
    x = get("https://www.youtube.com/feeds/videos.xml?channel_id=" + cid)
    v = [int(n) for n in re.findall(r'<media:statistics views="(\d+)"', x)]
    return statistics.median(v) if v else 0

def opening(t):  # the title "shape": its first two words, lowercased
    w = re.findall(r"[a-z']+", re.sub(r"#\w+", "", t.lower()))
    return " ".join(w[:2]) if w else ""

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("query")
    ap.add_argument("--kind", choices=["shorts", "videos"], default="shorts"); ap.add_argument("--when", choices=["week", "month", "year", "all"], default="month")
    ap.add_argument("--title"); ap.add_argument("--outliers", type=int, default=0); ap.add_argument("--json")
    ap.add_argument("--popular", action="store_true", help="sort by view count instead of relevance (find the winners)")
    a = ap.parse_args()
    try:
        res = search(a.query, a.kind, a.when, a.popular)
    except Exception as e:
        sys.exit(f"search failed ({e}); YouTube may have changed its page. Check by hand before trusting any numbers.")
    if not res: sys.exit("no results. Either the search is too narrow (Shorts + 'year' often comes back empty), or YouTube served an empty page, "
                         "which it does after many searches in a few minutes. Wait 10+ minutes before retrying; never loop it.")
    res.sort(key=lambda r: -r["views"])
    print(f'"{a.query}" - {a.kind}, {a.when}{", by popularity" if a.popular else ""}: {len(res)} results')
    for r in res: print(f'{r["views"]:>11,}  {r["age"]:<14} {r["length"]:>6}  {r["title"][:58]:<58}  {r["channel"][:24]}')
    vs = [r["views"] for r in res]
    print(f"\nmedian {int(statistics.median(vs)):,} views | top {vs[0]:,} | {sum(v >= 10000 for v in vs)} of {len(vs)} over 10K")
    shapes = {}
    for r in res: shapes[opening(r["title"])] = shapes.get(opening(r["title"]), 0) + 1
    top = sorted(shapes.items(), key=lambda kv: -kv[1])[:3]
    print("most common title openings: " + ", ".join(f'"{k} ..." x{n}' for k, n in top))
    if a.title:
        sims = sorted(((SequenceMatcher(None, a.title.lower(), r["title"].lower()).ratio(), r["title"]) for r in res), reverse=True)
        same = sum(1 for r in res if opening(r["title"]) == opening(a.title))
        print(f'\nour title: "{a.title}" ({len(a.title)} chars)')
        print(f"closest match {sims[0][0]:.0%}: \"{sims[0][1][:70]}\" | same opening as {same} of {len(res)}")
        print("verdict: " + ("too close to the pack, pick a different shape" if sims[0][0] >= 0.75 or same > len(res) // 3 else "stands out from these results"))
    if a.outliers:
        print("\noutliers (views / the channel's median of its last 15 uploads):")
        done = set()
        for r in res:
            if len(done) >= min(a.outliers, 8): break
            if not r["channel_id"] or r["channel_id"] in done: continue
            done.add(r["channel_id"]); time.sleep(1.0)
            try: med = channel_median(r["channel_id"])
            except Exception: med = 0
            r["channel_median"] = med; r["ratio"] = round(r["views"] / med, 1) if med else None
            print(f'  {r["ratio"] if r["ratio"] is not None else "?":>6}x  {r["views"]:>10,} vs median {int(med):>9,}  {r["title"][:50]}  ({r["channel"][:20]})')
    if a.json: json.dump({"query": a.query, "kind": a.kind, "when": a.when, "results": res}, open(a.json, "w", encoding="utf-8"), indent=1)

if __name__ == "__main__":
    main()
