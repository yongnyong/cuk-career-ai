"""Collect public JobKorea listings with resumable progress and explicit coverage."""
import argparse
import csv
import hashlib
import json
import re
import time
import subprocess
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from .career.robots_policy import RobotsDenied, assert_allowed

BASE_URL = "https://www.jobkorea.co.kr"
LIST_URL = f"{BASE_URL}/recruit/joblist"
OUTPUT_DIR = Path(__file__).resolve().parents[1] / ".collection/jobkorea"
HEADINGS = re.compile(
    r"(?P<preferred>우대\s*(?:사항|조건|요건|전공)|이런\s*분(?:들)?(?:이면|이시면|이|은)?\s*(?:더\s*)?좋(?:아요|습니다)|preferred\s+qualifications)"
    r"|(?P<required>자격\s*요건|지원\s*자격|필수\s*(?:사항|요건|조건)|이런\s*분(?:들)?(?:을|이)?\s*(?:찾고\s*있어요|찾습니다|찾아요|필요해요)|(?:required\s+)?qualifications)"
    r"|(?P<other>주요\s*업무|담당\s*업무|모집\s*분야|근무\s*조건|전형\s*절차|지원\s*방법|이런\s*업무를\s*해요|기타\s*사항|채용\s*절차|이런\s*조건에서\s*근무할\s*예정이에요|함께하면\s*이런\s*점들이\s*좋아요|합류\s*여정은\s*이렇게\s*진행돼요|지원\s*시\s*유의해주세요|근무지\s*주소|사업장\s*복리후생|전사\s*복리후생|이런\s*기술이\s*필요해요|복지\s*사항|복리\s*후생)", re.I)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class AccessStopped(RuntimeError):
    pass


class Client:
    def __init__(self, interval):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "CUK-Career-Research/0.2"
        self.interval = interval
        self.previous = 0.0

    def request(self, method, url, **kwargs):
        assert_allowed(self.session, url)
        for attempt in range(3):
            time.sleep(max(0, self.interval - (time.monotonic() - self.previous)))
            self.previous = time.monotonic()
            try:
                response = self.session.request(method, url, timeout=30, allow_redirects=False, **kwargs)
            except requests.RequestException:
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)
                continue
            if 300 <= response.status_code < 400:
                raise AccessStopped(f'Redirect requires separate robots verification: {url}')
            if response.status_code in (401, 403, 429):
                raise AccessStopped(f"Access stopped ({response.status_code}): {url}")
            if response.status_code >= 500 and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            response.raise_for_status()
            soup = BeautifulSoup(response.content, "html.parser")
            if re.search(r"captcha|access denied|보안문자|접근이 차단", clean_text(soup.title), re.I) or soup.select_one("#captcha, .g-recaptcha"):
                raise AccessStopped(f"Access challenge: {url}")
            return soup


def clean_text(element):
    return element.get_text(" ", strip=True) if element else ""


def fetch_search_page(client, page, career="all"):
    data = {"page": str(page), "pagesize": "40", "order": "20", "tabindex": "0",
            "direct": "0", "onePick": "0", "confirm": "0", "profile": "0"}
    if career == "entry":
        data["condition[career]"] = "1"
    return client.request("POST", f"{BASE_URL}/Recruit/Home/_GI_List/", data=data,
        headers={"Referer": LIST_URL, "X-Requested-With": "XMLHttpRequest"})


def listing_rows(soup, career="all"):
    posts = []
    for row in soup.select("tr.devloopArea"):
        link = row.select_one(".tplTit .titBx strong a[href*='/Recruit/GI_Read/']")
        if not link:
            continue
        match = re.search(r"/Recruit/GI_Read/(\d+)", link["href"])
        if not match:
            continue
        tags = [clean_text(tag) for tag in row.select(".tplTit .etc .cell")]
        if career == "entry" and not entry_candidate({"career_label": tags[0] if tags else ""}):
            continue
        posts.append(dict(job_id=match[1], company=clean_text(row.select_one(".tplCo a")),
            title=clean_text(link), career_label=tags[0] if tags else "", list_tags=tags,
            list_text=clean_text(row), original_url=f"{BASE_URL}/Recruit/GI_Read/{match[1]}"))
    return posts


def entry_candidate(post):
    label = re.sub(r"\s+", "", post.get("career_label", ""))
    return label == "경력무관" or bool(re.match(r"^신입(?:$|[·/,+])", label))


def requirement_blocks(text, source_url):
    matches = list(HEADINGS.finditer(text))
    blocks = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        content = text[match.end():end].strip(" :：\n\t-•")
        if not content:
            continue
        heading = match.group()
        kind = match.lastgroup
        blocks.append(dict(kind=kind, heading=heading, text=content, source_url=source_url))
    return blocks


def detail_data(soup, source_url="", *, frame=False):
    for element in soup.select("script, style, noscript, header, footer, nav, .recruit-recommend, .recommend-list"):
        element.decompose()
    title = clean_text(soup.title)
    roots = soup.select("#details-section, #gibberish, .tbDetailWrap, .artReadJobSum, .recruit-detail, .readSumWrap")
    roots = [root for root in roots if not any(parent in roots for parent in root.parents)]
    if frame:
        roots = [soup.body or soup]
    if not roots:
        return dict(detail_title=title, detail_text="", detail_html="", detail_sources=[], requirement_blocks=[], detail_status="unrecognized_layout")
    text = "\n".join(root.get_text("\n", strip=True) for root in roots)
    html = "\n".join(str(root) for root in roots)
    blocks = requirement_blocks(text, source_url)
    has_requirements = any(block["kind"] in ("required", "preferred") for block in blocks)
    mixed_table = False
    for root in roots:
        for row in root.select("tr"):
            cells = row.find_all(["td", "th"], recursive=False)
            labels = [clean_text(cell) for cell in cells if not cell.find("table") and len(clean_text(cell)) <= 60]
            kinds = {match.lastgroup for label in labels for match in HEADINGS.finditer(label)}
            if len(cells) > 1 and {"required", "preferred"} <= kinds:
                mixed_table = True
                break
    images = [{"url": urljoin(source_url, image.get("src") or image.get("data-src") or ""),
               "alt": image.get("alt", "")} for root in roots for image in root.select("img[src], img[data-src]")]
    return dict(detail_title=title, detail_text=text, detail_html=html,
        detail_sources=[dict(url=source_url, html=html, sha256=hashlib.sha256(html.encode()).hexdigest())],
        requirement_blocks=blocks, images=images,
        detail_status="table_review_needed" if mixed_table else "requirements_found" if has_requirements else "image_review_needed" if images else "requirements_not_found")


def detail_frame_urls(soup, base_url):
    urls = [frame["src"] for frame in soup.select("iframe[src]")]
    # The current React page publishes the iframe URL in its hydration payload.
    # Decode JSON only, without executing embedded JavaScript.
    decoder = json.JSONDecoder()
    for script in soup.select("script:not([src])"):
        text = script.string or ""
        for marker in re.finditer(r"self\.__next_f\.push\(", text):
            try:
                payload, _ = decoder.raw_decode(text[marker.end():])
            except ValueError:
                continue
            if isinstance(payload, list) and len(payload) > 1 and isinstance(payload[1], str):
                urls.extend(re.findall(r'"src":"([^"\s]*GI_Read_Comt[^"\s]*)"', payload[1]))
    return list(dict.fromkeys(urljoin(base_url, url) for url in urls))


def collect_detail(client, post):
    url = post["original_url"]
    soup = client.request("GET", url)
    frame_urls = detail_frame_urls(soup, url)
    # A closed notice is a specific banner, not a word in the navigation.
    closed = soup.select_one(".closed, .endMsg, .deadlineEnd, .recruit-end")
    if closed and re.search(r"마감|종료", clean_text(closed)):
        return dict(detail_status="closed", status="closed", detail_checked_at=timestamp(), detail_text="", detail_html="", detail_sources=[], requirement_blocks=[])
    result = detail_data(soup, url)
    frames = []
    frame_errors = []
    for frame_url in frame_urls:
        parsed = urlsplit(frame_url)
        if parsed.scheme not in ("http", "https") or parsed.netloc != "www.jobkorea.co.kr":
            continue
        if not re.search(r"GI_Read|GI_Read_Comt|ReadDetail|JobDetail", parsed.path, re.I):
            continue
        try:
            frames.append(detail_data(client.request("GET", frame_url), frame_url, frame=True))
        except requests.RequestException as error:
            frame_errors.append(str(error))
    if frames:
        parts = [result, *frames]
        result["detail_text"] = "\n".join(part["detail_text"] for part in parts if part["detail_text"])
        result["detail_sources"] = [source for part in parts for source in part.get("detail_sources", [])]
        result["detail_html"] = "\n".join(source["html"] for source in result["detail_sources"])
        result["requirement_blocks"] = [block for part in parts for block in part["requirement_blocks"]]
        result["images"] = [image for part in parts for image in part.get("images", [])]
        statuses = {part["detail_status"] for part in parts}
        result["detail_status"] = "table_review_needed" if "table_review_needed" in statuses else "requirements_found" if "requirements_found" in statuses else "image_review_needed" if result["images"] else "requirements_not_found"
    result["frame_errors"] = frame_errors
    result["status"] = "ok" if result["detail_status"] == "requirements_found" and not frame_errors else "needs_review"
    result["detail_checked_at"] = timestamp()
    return result


def save(payload, directory):
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "posts.json"
    temporary = directory / "posts.json.tmp"
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    # Windows readers and antivirus may briefly hold the destination open.
    for attempt in range(8):
        try:
            temporary.replace(target)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.25 * (attempt + 1))


def run(arguments):
    directory = arguments.output
    target = directory / "posts.json"
    payload = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {"posts": []}
    posts = {post["job_id"]: post for post in payload["posts"]}
    run_state = payload.get("run", {})
    if arguments.resume:
        if run_state.get("career") != arguments.career or run_state.get("schema") != 2:
            raise ValueError("No matching checkpoint. Run once without --resume.")
    else:
        run_state = dict(schema=2, career=arguments.career, started_at=timestamp(), next_page=1,
                         phase="list", seen_ids=[], fingerprints=[], page_counts=[], stop_reason=None,
                         detail_attempted=[])
    payload.update(source=LIST_URL, filter=f"career={arguments.career}", run=run_state)
    run_state["last_error"] = None
    seen = set(run_state["seen_ids"])
    fingerprints = set(run_state["fingerprints"])
    client = Client(arguments.interval)
    last_app_sync = 0.0

    def checkpoint(force_sync=False):
        nonlocal last_app_sync
        payload["posts"] = list(posts.values())
        run_state["seen_ids"] = sorted(seen)
        payload["collected_at"] = timestamp()
        save(payload, directory)
        if getattr(arguments, 'sync_app', False) and (force_sync or time.monotonic() - last_app_sync >= 300):
            last_app_sync = time.monotonic()
            app_root = arguments.app_root.resolve()
            python = app_root / 'api/.venv/Scripts/python.exe'
            try:
                synced = subprocess.run([str(python), '-X', 'utf8', '-m', 'app.import_jobkorea',
                    '--input', str(target.resolve()), '--target', str(app_root / 'api/career.db')],
                    cwd=app_root / 'api', capture_output=True, text=True, encoding='utf-8', check=True, timeout=180)
                run_state['app_sync_at'] = timestamp()
                run_state['app_sync_error'] = None
                print('App sync: ' + synced.stdout.strip(), flush=True)
            except (OSError, subprocess.SubprocessError) as error:
                run_state['app_sync_error'] = str(error)
                print('App sync failed: ' + str(error), flush=True)

    try:
        while run_state["phase"] == "list":
            page = run_state["next_page"]
            if arguments.pages and page > arguments.pages:
                run_state["stop_reason"] = "page_limit"
                break
            soup = fetch_search_page(client, page, arguments.career)
            rows = listing_rows(soup, arguments.career)
            if not rows:
                empty = soup.select_one(".tplListNo, .noData, .no-data, .noResult")
                run_state["stop_reason"] = "explicit_empty_page" if empty else "empty_or_changed_layout"
                run_state["phase"] = "details"
                break
            fingerprint = hashlib.sha256("|".join(sorted(row["job_id"] for row in rows)).encode()).hexdigest()
            if fingerprint in fingerprints:
                run_state["stop_reason"] = "repeated_page"
                run_state["phase"] = "details"
                break
            total = soup.select_one(".tplList .total strong, .tplListInfo .total strong, .totalCount, #totalCount")
            if total:
                number = re.search(r"[\d,]+", clean_text(total))
                if number:
                    run_state["reported_total"] = int(number[0].replace(",", ""))
            fingerprints.add(fingerprint)
            run_state["fingerprints"].append(fingerprint)
            new_count = sum(row["job_id"] not in seen for row in rows)
            for row in rows:
                posts[row["job_id"]] = {**posts.get(row["job_id"], {}), **row, "last_seen_at": timestamp()}
                seen.add(row["job_id"])
            run_state["page_counts"].append(dict(page=page, found=len(rows), new=new_count))
            run_state["next_page"] = page + 1
            checkpoint()
            print(f"Page {page}: {len(rows)} rows, {len(seen)} unique this run", flush=True)
        # At a manual page limit, process the discovered portion and keep the list cursor resumable.
        attempted = 0
        detail_attempted = set(run_state.setdefault("detail_attempted", []))
        for job_id in sorted(seen):
            post = posts[job_id]
            if job_id in detail_attempted and not arguments.refresh_details:
                continue
            checked = post.get("detail_checked_at", "")
            try:
                fresh = datetime.fromisoformat(checked) > datetime.now(timezone.utc) - timedelta(hours=arguments.refresh_hours)
            except (ValueError, TypeError):
                fresh = False
            if fresh and post.get("status") in ("ok", "closed") and not arguments.refresh_details:
                continue
            if arguments.max_details and attempted >= arguments.max_details:
                break
            attempted += 1
            try:
                post.update(collect_detail(client, post))
                post.pop("detail_error", None)
            except requests.RequestException as error:
                post.update(status="fetch_error", detail_error=str(error), detail_status="fetch_error")
            detail_attempted.add(job_id)
            run_state["detail_attempted"] = sorted(detail_attempted)
            if attempted % 20 == 0:
                checkpoint()
            print(f"Detail {attempted}: {job_id} {post.get('detail_status')}", flush=True)
    except (RobotsDenied, AccessStopped, requests.RequestException, KeyboardInterrupt) as error:
        run_state["last_error"] = str(error) or type(error).__name__
        raise
    finally:
        run_state["observed_count"] = len(seen)
        run_state["coverage_verified"] = False
        # A mutable search list is not a snapshot. End-of-list alone cannot prove full coverage.
        run_state["reported_total_matches"] = (run_state.get("reported_total") == len(seen)
            if "reported_total" in run_state else None)
        run_state["detail_counts"] = dict(Counter(posts[i].get("detail_status", "pending") for i in seen))
        checkpoint(force_sync=True)
        with (directory / "posts.csv").open("w", encoding="utf-8-sig", newline="") as file:
            columns = ["job_id", "company", "title", "career_label", "original_url", "detail_status", "detail_text", "last_seen_at"]
            writer = csv.DictWriter(file, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(posts.values())
    print(f"Saved {len(posts)} historical / {len(seen)} seen this run. Stop: {run_state['stop_reason']}. Details: {run_state['detail_counts']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=0, help="Maximum page number; 0 follows until end or repeated page")
    parser.add_argument("--career", choices=("all", "entry"), default="entry")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--refresh-details", action="store_true")
    parser.add_argument("--refresh-hours", type=float, default=24)
    parser.add_argument("--max-details", type=int, default=0, help="0 processes all discovered records")
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--sync-app", action="store_true", help="Sync the application career DB every five minutes and on exit")
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    if args.pages < 0 or args.max_details < 0 or args.interval < 0.5 or args.refresh_hours < 0:
        parser.error("pages/max-details/refresh-hours must be nonnegative; interval must be >= 0.5")
    try:
        run(args)
    except (RobotsDenied, AccessStopped, requests.RequestException, OSError, ValueError, KeyboardInterrupt) as error:
        parser.exit(1, f"Stopped with checkpoint saved where available: {error}\n")


if __name__ == "__main__":
    main()
