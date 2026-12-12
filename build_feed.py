#!/usr/bin/env python3
"""Rebuild the Kukuna Collection Pinterest catalog feed from the live Squarespace store.

Usage:  python3 build_feed.py [--out pinterest-feed.csv] [--no-check]
Read-only: only fetches public pages/JSON from https://www.kukunacollection.com.
Outputs: pinterest-feed.csv and feed-check-report.txt (HTTP status of every link + image).
Needs no secrets or API keys: it only reads public Squarespace pages.
Title spelling is fixed in the feed only (TITLE_FIXES); the live Squarespace site is not changed.
"""
import csv, html, json, re, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

BASE = "https://www.kukunacollection.com"
COLLECTION = BASE + "/artprints"          # the store collection page
UA = {"User-Agent": "Mozilla/5.0 (KukunaFeedBuilder; +https://www.kukunacollection.com)"}
GPC = "Home & Garden > Decor > Artwork > Posters, Prints, & Visual Artwork"
COLUMNS = ["id", "title", "description", "link", "image_link", "price", "availability",
           "additional_image_link", "product_type", "google_product_category", "brand",
           "condition", "item_group_id", "size", "variant_names", "variant_values"]
# additional_image_link: Pinterest accepts up to 10 additional images per item and "will create a new pin
# for every additional image link" (help.pinterest.com, retail catalogs spec; error 155 if over 10).
PINTEREST_MAX_ADDITIONAL = 10
MAX_EXTRA_IMAGES = 4   # Phil approved the lifestyle/room mockups: 4 per product = about 248 extra Pins. Raise up to 10 if wanted.
INCLUDE_EXTRA_IMAGES = True   # set False to leave additional_image_link empty

# Feed-only title corrections: (pattern, replacement, label). Applied to the title column only; links/URLs untouched.
O = "\u02bb"   # Hawaiian ʻokina
TITLE_FIXES = [
    (r"\bHibicus\b", "Hibiscus", "Hibicus -> Hibiscus (typo)"),
    (r"(?<![\w" + O + r"])[IĪ]ao\b", O + "Īao", "Iao -> ʻĪao"),
    (r"\bHaleakala\b", "Haleakalā", "Haleakala -> Haleakalā"),
    (r"(?<![\w" + O + r"])K[aā](?:'|\u2018|\u2019|" + O + r")?anapali\b", "Kā" + O + "anapali", "Kaanapali -> Kāʻanapali"),
    (r"\bNapili\b", "Nāpili", "Napili -> Nāpili"),
    (r"(?<![\w" + O + r"])Hawaii\b", "Hawai" + O + "i", "Hawaii -> Hawaiʻi"),
    # other clear Maui/Hawaii place names, in case new products use them
    (r"\bLanai\b", "Lāna" + O + "i", "Lanai -> Lānaʻi"),
    (r"(?<![\w" + O + r"])Paia\b", "Pā" + O + "ia", "Paia -> Pāʻia"),
    (r"\bKihei\b", "Kīhei", "Kihei -> Kīhei"),
    (r"\bMakena\b", "Mākena", "Makena -> Mākena"),
    (r"\bHana\b", "Hāna", "Hana -> Hāna"),
    (r"\bMolokai\b", "Moloka" + O + "i", "Molokai -> Molokaʻi"),
    (r"(?<![\w" + O + r"])Oahu\b", "O" + O + "ahu", "Oahu -> Oʻahu"),
    (r"\bKauai\b", "Kaua" + O + "i", "Kauai -> Kauaʻi"),
]
TITLE_CHANGES = {}   # original title -> (new title, [labels])

def fix_title(title):
    new, labels = title, []
    for pat, rep, label in TITLE_FIXES:
        n2 = re.sub(pat, rep, new)
        if n2 != new: labels.append(label)
        new = n2
    if new != title: TITLE_CHANGES[title] = (new, labels)
    return new

VARIANT_IMAGE = re.compile(r"enhanced-matte-paper-poster|transparent", re.I)   # Printful per-size images, not gallery mockups

def https(u):
    return "https://" + u[len("http://"):] if u.startswith("http://") else u

def gallery_urls(item):
    """Product gallery images in display order, minus Printful per-size variant images and duplicates."""
    imgs = sorted(item.get("items") or [], key=lambda x: x.get("displayIndex", 0))
    urls = []
    for x in imgs:
        u = x.get("assetUrl")
        if not u or VARIANT_IMAGE.search((x.get("filename") or "") + " " + u): continue
        u = https(u)
        if u not in urls: urls.append(u)
    if not urls and item.get("assetUrl"): urls = [https(item["assetUrl"])]
    return urls, imgs
OUT = "pinterest-feed.csv"
CHECK = True
if "--out" in sys.argv: OUT = sys.argv[sys.argv.index("--out") + 1]
if "--no-check" in sys.argv: CHECK = False

def get_json(url, tries=5):
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception:
            if n == tries - 1: raise
            time.sleep(2 * (n + 1))

def status(url):
    """HTTP status of a URL after redirects (HEAD, falling back to GET; retried on network errors)."""
    for method in ("HEAD", "GET", "GET", "GET"):
        try:
            req = urllib.request.Request(url, headers=UA, method=method)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.geturl()
        except urllib.error.HTTPError as e:
            if method == "GET" and e.code != 429: return e.code, url
        except Exception as e:
            if method == "GET": return "ERR " + str(e)[:60], url
    return "ERR", url

def to_text(h):
    h = re.sub(r"<br\s*/?>", " ", h or "")
    h = re.sub(r"</p>", " ", h)
    h = html.unescape(re.sub(r"<[^>]+>", "", h))
    return re.sub(r"\s+", " ", h).strip()

def clean_description(excerpt, title):
    """Story part of the description + a short, fixed specs line. <= 500 chars, plain text."""
    t = to_text(excerpt)
    m = re.search(r"(Printed on thick|Part of the Kukuna|Frame not included|•)", t)
    story = (t[:m.start()] if m else t).strip()
    tail = " Museum-quality matte art print, custom printed when you order. Frame not included. Made with aloha in Maui."
    if not story: story = f"{title}, an original Maui art print by Kukuna Collection."
    room = 500 - len(tail)
    if len(story) > room:
        cut = story[:room]
        sent = max(cut.rfind(". "), cut.rfind("! "))
        story = cut[:sent + 1] if sent > 150 else cut.rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return (story + tail).strip()[:500]

THEMES = [  # (product_type, keywords) - first match wins; simple keyword guess from title, then description
    ("Art Prints > Whales & Sea Life", r"whale|honu|turtle|fish|humuhumu|tang|seahorse|manta|dolphin|coral"),
    ("Art Prints > Birds & Wildlife", r"heron|nene|bird|egret|gecko"),
    ("Art Prints > Tropical Flowers", r"hibisc|plumeria|protea|lavender|magnolia|flower|bouquet|botanical|orchid|ginger|bloom"),
    ("Art Prints > Tropical Fruit", r"papaya|mango|banana|pineapple|coconut|fruit"),
    ("Art Prints > Maui Landscapes", r"haleakal|iao|ʻīao|valley|mountain|plantation|river|drive|view"),
    ("Art Prints > Beaches & Sunsets", r"beach|sunset|bay|surf|umbrella|palm|path|ocean|shore|paradise|rainbow|kaanapali|wailea|napili|ulua|charley"),
]
def product_type(title, text):
    for name, rx in THEMES:
        if re.search(rx, title.lower()): return name
    for name, rx in THEMES:
        if re.search(rx, (title + " " + text).lower()): return name
    return "Art Prints > Hawaii Art"

def size_label(v):
    s = (v.get("attributes") or {}).get("Size") or " ".join(v["attributes"].values())
    return s.replace("″", "").replace("×", "x").replace(" ", "") + " in"

def main():
    coll = get_json(COLLECTION + "?format=json")
    slugs = [i["urlId"] for i in coll["items"] if i.get("workflowState") == 1]   # 1 = published
    rows, notes = [], []
    for slug in slugs:
        item = get_json(f"{BASE}/artprints/p/{slug}?format=json")["item"]
        sc = item["structuredContent"]
        if item.get("workflowState") != 1: continue
        urls, imgs = gallery_urls(item)
        if imgs:
            try:
                w, h = map(int, imgs[0]["originalSize"].split("x"))
                if w < 1000 or h < 1500: notes.append(f"WARNING {slug}: cover image {w}x{h} is under Pinterest's 1000x1500 minimum")
            except Exception: notes.append(f"NOTE {slug}: cover image size unknown")
        if any("," in u for u in urls): notes.append(f"WARNING {slug}: image URL contains a comma")
        if not urls:
            notes.append(f"SKIPPED {slug}: no image"); continue
        link = BASE + item["fullUrl"]
        title = fix_title(item["title"].strip())
        text = to_text(item.get("excerpt"))
        desc = clean_description(item.get("excerpt"), title)
        ptype = product_type(title, text)
        ftitle = title if re.search(r"print|poster", title, re.I) else f"{title} Art Print"
        for v in sc["variants"]:
            in_stock = v.get("unlimited") or v.get("qtyInStock", 0) > 0
            price = v["salePriceMoney"]["value"] if v.get("onSale") else v["priceMoney"]["value"]
            rows.append({
                "id": v["id"], "title": f"{ftitle}, {size_label(v)}", "description": desc, "link": link,
                "image_link": urls[0], "price": f"{float(price):.2f} USD",
                "availability": "in stock" if in_stock else "out of stock",
                "additional_image_link": ",".join(urls[1:1 + min(MAX_EXTRA_IMAGES, PINTEREST_MAX_ADDITIONAL)]) if INCLUDE_EXTRA_IMAGES else "",
                "product_type": ptype, "google_product_category": GPC, "brand": "Kukuna Collection",
                "condition": "new", "item_group_id": item["id"], "size": size_label(v), "variant_names": "Size", "variant_values": size_label(v)})
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS); w.writeheader(); w.writerows(rows)
    groups = {}
    for r in rows: groups.setdefault(r["item_group_id"], r)
    extra_counts = [len([x for x in r["additional_image_link"].split(",") if x]) for r in groups.values()]
    uniq_extra = {x for r in groups.values() for x in r["additional_image_link"].split(",") if x}
    lines = [f"Kukuna Collection Pinterest feed check, generated {time.strftime('%Y-%m-%d %H:%M')} HST (box clock)",
             f"Products: {len(groups)}", f"Variant rows: {len(rows)}",
             f"Unique ids: {len({r['id'] for r in rows})}",
             f"Main images (image_link), unique: {len({r['image_link'] for r in rows})}",
             f"Extra images (additional_image_link): {sum(extra_counts)} product/image pairs across products, {len(uniq_extra)} unique URLs",
             f"Extra images per product: min {min(extra_counts)}, max {max(extra_counts)} (Pinterest limit {PINTEREST_MAX_ADDITIONAL}; cap set to {MAX_EXTRA_IMAGES if INCLUDE_EXTRA_IMAGES else 0})",
             f"Rows with more than {PINTEREST_MAX_ADDITIONAL} additional images: {len([r for r in rows if len([x for x in r['additional_image_link'].split(',') if x]) > PINTEREST_MAX_ADDITIONAL])}",
             f"Rows where an additional image repeats the main image or another additional image: {len([r for r in rows if (lambda a: len(a) != len(set(a)) or r['image_link'] in a)([x for x in r['additional_image_link'].split(',') if x])])}",
             f"Rows with a comma inside an image URL: {len([r for r in rows if ',' in r['image_link']])}",
             "", "Title fixes (feed only; live Squarespace titles and URLs unchanged):"]
    lines += [f"  {o}  ->  {n}" for o, (n, _) in sorted(TITLE_CHANGES.items())] or ["  (none)"]
    lines += ["", *notes] if notes else [""]
    if CHECK:
        links = sorted({r["link"] for r in rows})
        mains = sorted({r["image_link"] for r in rows})
        extras = sorted(uniq_extra)
        allx = sorted({x for r in rows for x in r["additional_image_link"].split(",") if x})
        urls = sorted(set(links) | set(mains) | set(allx))
        with ThreadPoolExecutor(12) as ex: res = dict(zip(urls, ex.map(status, urls)))
        def summ(name, us):
            bad = [u for u in us if res[u][0] != 200]
            return [f"{name}: {len(us)} checked, {len(us) - len(bad)} returned 200, {len(bad)} non-200"] + [f"  {res[u][0]} {u} -> {res[u][1]}" for u in bad]
        redir = [u for u in links if res[u][1].rstrip("/") != u.rstrip("/")]
        lines += summ("Product links", links) + [f"  redirected: {u} -> {res[u][1]}" for u in redir]
        lines += summ("Main image URLs", mains)
        lines += summ("Additional image URLs", allx)
        bad = {u: s for u, s in res.items() if s[0] != 200}
        lines += [f"All URLs checked: {len(urls)}", f"Non-200: {len(bad)}"]
        lines.append(f"Non-https URLs: {len([u for u in urls if not u.startswith('https://')])}")
    lines.append(f"Descriptions over 500 chars: {len([r for r in rows if len(r['description']) > 500])}")
    lines.append(f"Titles over 150 chars: {len([r for r in rows if len(r['title']) > 150])}")
    open("feed-check-report.txt", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))

if __name__ == "__main__":
    main()
