import os, re, time
from datetime import datetime, timezone
import requests
from playwright.sync_api import sync_playwright

URL = os.environ.get("TARGET_URL", "https://starcineplex.com/movies/dune-part-three")
DATE_LABEL = os.environ.get("DATE_LABEL", "25 Dec")          # text on the date tab
NO_SHOWS = os.environ.get("NO_SHOWS_TEXT", "no shows at star cineplex").lower()
TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
CHECKS = int(os.environ.get("CHECKS", "4"))
INTERVAL = int(os.environ.get("INTERVAL", "60"))
TEST = os.environ.get("TEST_MODE", "").lower() == "true"
TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\s?(am|pm)\b", re.I)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def now():
    return datetime.now(timezone.utc).strftime("%H:%M:%S UTC")


def ntfy(title, message):
    if not TOPIC:
        print("NTFY_TOPIC secret is not set - cannot send phone alert")
        return
    try:
        requests.post(
            f"https://ntfy.sh/{TOPIC}",
            data=message.encode("utf-8"),
            headers={"Title": title, "Priority": "5", "Tags": "movie_camera", "Click": URL},
            timeout=15,
        )
        print("ntfy sent")
    except Exception as e:
        print("ntfy failed:", e)


LAST_SNIPPET = ""


def read_state(page):
    global LAST_SNIPPET
    """Returns (state, initial_has_times). state: shows | none | unknown | no_tab"""
    page.goto(URL, wait_until="domcontentloaded", timeout=45000)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    try:
        page.get_by_text(DATE_LABEL, exact=True).first.wait_for(timeout=20000)
    except Exception:
        pass
    initial = page.inner_text("body")
    initial_has_times = bool(TIME_RE.search(initial))
    LAST_SNIPPET = f"[{page.title()}] " + re.sub(r"\s+", " ", initial)[:200]
    print("PAGE TITLE:", page.title(), "| URL:", page.url)
    print("PAGE TEXT:", re.sub(r"\s+", " ", initial)[:600])

    tab = page.get_by_text(DATE_LABEL, exact=True).first
    if tab.count() == 0:
        return "no_tab", initial_has_times
    tab.click(timeout=10000)
    page.wait_for_timeout(3000)  # let the new date's data replace the old

    state = "unknown"
    for _ in range(10):
        t = page.inner_text("body").lower()
        if NO_SHOWS in t:
            state = "none"
            break
        if TIME_RE.search(t):
            state = "shows"
            break
        page.wait_for_timeout(1000)

    if state == "shows":  # confirm with a second read so stale content can't fool us
        page.wait_for_timeout(2500)
        t = page.inner_text("body").lower()
        if NO_SHOWS in t or not TIME_RE.search(t):
            state = "unknown"
    return state, initial_has_times


def main():
    checks = 1 if TEST else CHECKS
    start = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
        for i in range(checks):
            ctx = browser.new_context(user_agent=UA, locale="en-US", viewport={"width": 1366, "height": 900})
            page = ctx.new_page()
            apis = []
            if TEST:
                page.on("response", lambda r: apis.append(r.url) if "json" in (r.headers.get("content-type") or "") else None)
            try:
                state, initial_times = read_state(page)
                print(f"[{now()}] {DATE_LABEL}: {state} | showtimes visible on initial load: {initial_times}")
                if TEST:
                    for u in apis[:15]:
                        print("  json response:", u)
                    ntfy("Dune tracker test",
                         f"Test OK. {DATE_LABEL} status: {state}. Showtimes seen on first load: {initial_times}. Page: {LAST_SNIPPET}")
                if state == "shows":
                    ntfy(f"Dune Part 3 - {DATE_LABEL} tickets are live!",
                         f"Star Cineplex now has shows on {DATE_LABEL}. Open and book now.")
                    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
                        f.write("found=true\n")
                    return
            except Exception as e:
                print(f"[{now()}] error: {e}")
                if TEST:
                    ntfy("Dune tracker test", f"Notifications work, but loading the site failed: {e}")
            finally:
                ctx.close()
            if i < checks - 1:
                time.sleep(max(1, start + (i + 1) * INTERVAL - time.time()))
        browser.close()


if __name__ == "__main__":
    main()
