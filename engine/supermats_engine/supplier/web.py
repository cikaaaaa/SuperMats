"""Supplier product pages: material pictures and product details.

Only the one page the user pasted is read (and, for a list page, the product
pages the user then picks), with an ordinary browser-like request. Nothing is
crawled. Pictures are downloaded to the engine's work folder.

Works on any site that puts its pictures in the HTML. Two common shop systems
are recognised so the full-size original is fetched instead of a thumbnail:
Laravel "media library" conversions (/storage/<id>/conversions/...) and
HikaShop thumbnails (/upload/thumbnails/<size>/...). WordPress-style
"-300x200" names and Shopify "_600x" names are handled the same way.
"""

from __future__ import annotations

import concurrent.futures as cf
import io
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from html.parser import HTMLParser

from PIL import Image

from ..jobs import NO_JOB, Job
from . import SupplierError, details

log = logging.getLogger("supermats.supplier")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 SuperMats"
)
TIMEOUT_S = 25
MAX_PAGE_BYTES = 6 * 1024 * 1024
MAX_IMAGE_BYTES = 60 * 1024 * 1024
MAX_IMAGES = 24
MIN_SIDE_PX = 120  # smaller pictures are icons
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp")
_SKIP_WORDS = re.compile(
    r"logo|icon|sprite|favicon|avatar|placeholder|loading|spinner|banner|flag|payment|"
    r"share|social|facebook|twitter|instagram|pinterest|whatsapp|youtube|og-cover|blank\.|"
    r"[-_]bg\b|bg[-_]|background",
    re.I,
)
# Room scenes and installation photos: still offered, but after the material itself.
_SCENE_WORDS = re.compile(r"[-_]sb\b|room|scene|interior|lifestyle|application|install|mood", re.I)
_VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "track",
    "wbr",
}


# ---------------------------------------------------------------- HTML tree


@dataclass
class Node:
    tag: str
    attrs: dict
    parent: Node | None = None
    children: list = field(default_factory=list)  # Node or str

    def text(self) -> str:
        parts = []
        for c in self.children:
            if isinstance(c, str):
                parts.append(c)
            elif c.tag not in ("script", "style", "noscript"):
                parts.append(c.text())
        return " ".join(" ".join(parts).split())

    def walk(self):
        yield self
        for c in self.children:
            if isinstance(c, Node):
                yield from c.walk()


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("document", {})
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k: (v or "") for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        if tag not in _VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, {k: (v or "") for k, v in attrs}, self.cur))

    def handle_endtag(self, tag):
        node = self.cur
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:  # unmatched end tags are ignored
            self.cur = node.parent

    def handle_data(self, data):
        if data.strip():
            self.cur.children.append(data)


def parse_html(html: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


# ---------------------------------------------------------------- fetching


def _check_url(url: str) -> str:
    url = (url or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise SupplierError("Paste a web address starting with http:// or https://")
    return url


def _get(
    url: str, limit: int, accept: str = "*/*", referer: str | None = None
) -> tuple[bytes, str, str]:
    """Body, content type and final URL (after redirects)."""
    headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Language": "en"}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 - http(s) only, checked
            body = resp.read(limit + 1)
            if len(body) > limit:
                raise SupplierError(f"{url} is too large to download")
            return body, resp.headers.get("Content-Type", ""), resp.geturl()
    except urllib.error.HTTPError as exc:
        hint = (
            " (the site refused automatic access; save the picture and import the file instead)"
            if exc.code in (401, 403, 429)
            else ""
        )
        raise SupplierError(f"The site answered {exc.code} {exc.reason}{hint}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise SupplierError(f"Could not reach the page: {reason}") from exc


def _decode(body: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type, re.I) or re.search(
        rb'<meta[^>]+charset=["\']?([\w-]+)', body[:4096], re.I
    )
    charset = m.group(1) if m else "utf-8"
    if isinstance(charset, bytes):
        charset = charset.decode("ascii", "ignore")
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- pictures


def original_urls(url: str) -> list[str]:
    """Full-size versions to try before a thumbnail URL, best first."""
    parts = urllib.parse.urlsplit(url)
    path = parts.path
    out = []

    def with_path(p: str) -> str:
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, p, "", ""))

    # Laravel media library: /storage/16264/conversions/Name_1220px-compression.jpg
    m = re.match(r"(.*/storage/\d+/)conversions/(.+)-[\w]+(\.\w+)$", path)
    if m:
        out.append(with_path(f"{m.group(1)}{m.group(2)}{m.group(3)}"))
    # HikaShop: /images/com_hikashop/upload/thumbnails/200x350fsO/file.jpg
    m = re.match(r"(.*/upload/)thumbnails/[^/]+/(.+)$", path)
    if m:
        out.append(with_path(m.group(1) + m.group(2)))
    # WordPress: name-300x200.jpg ; Shopify: name_600x.jpg or name_600x400.jpg
    m = re.match(r"(.+?)(?:-\d{2,4}x\d{2,4}|_\d{2,4}x(?:\d{2,4})?)(\.\w+)$", path)
    if m:
        out.append(with_path(m.group(1) + m.group(2)))
    return [u for u in out if u != url]


def _best_srcset(value: str) -> str | None:
    best, best_w = None, -1.0
    for part in value.split(","):
        bits = part.strip().split()
        if not bits:
            continue
        w = 0.0
        if len(bits) > 1:
            try:
                w = float(bits[1].rstrip("wx"))
            except ValueError:
                w = 0.0
        if w > best_w:
            best, best_w = bits[0], w
    return best


@dataclass
class Candidate:
    url: str
    label: str = ""
    rank: int = 0  # higher is more likely the material picture
    node: Node | None = None


def _image_candidates(root: Node, base: str) -> list[Candidate]:
    found: dict[str, Candidate] = {}

    def add(raw: str | None, label: str, rank: int, node: Node | None):
        if not raw or raw.startswith("data:"):
            return
        url = urllib.parse.urljoin(base, raw.strip())
        low = urllib.parse.urlsplit(url).path.lower()
        if low.endswith((".svg", ".gif", ".ico")) or _SKIP_WORDS.search(low):
            return
        old = found.get(url)
        if old is None or rank > old.rank:
            found[url] = Candidate(
                url, label or (old.label if old else ""), rank, node or (old.node if old else None)
            )

    for node in root.walk():
        a = node.attrs
        if node.tag == "meta" and a.get("property", a.get("name", "")).lower() in (
            "og:image",
            "twitter:image",
        ):
            add(a.get("content"), "", 2, None)
        elif node.tag == "img":
            src = (
                _best_srcset(a.get("data-srcset") or a.get("srcset") or "")
                or a.get("data-src")
                or a.get("data-lazy-src")
                or a.get("data-original")
                or a.get("src")
            )
            add(src, a.get("alt", "") or a.get("title", ""), 1, node)
            for key in ("data-zoom-image", "data-large_image", "data-full", "data-zoom"):
                add(a.get(key), a.get("alt", ""), 3, node)
        elif node.tag == "source" and a.get("srcset"):
            add(_best_srcset(a["srcset"]), "", 1, node)
        elif node.tag == "a" and urllib.parse.urlsplit(a.get("href", "")).path.lower().endswith(
            IMAGE_EXT
        ):
            text = node.text()
            add(
                a.get("href"),
                text,
                4
                if re.search(
                    r"download|full|large|hi.?res|original|zoom", text + a.get("class", ""), re.I
                )
                else 3,
                node,
            )
        style = a.get("style", "")
        for m in re.finditer(r"url\(['\"]?([^'\")]+)", style):
            add(m.group(1), "", 0, node)
    for data in _json_ld(root):
        if str(data.get("@type", "")).lower() != "product":
            continue
        for img in _as_list(data.get("image")):
            add(
                img.get("url") if isinstance(img, dict) else img, str(data.get("name", "")), 3, None
            )
    return list(found.values())


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _json_ld(root: Node) -> list[dict]:
    out = []
    for node in root.walk():
        if node.tag == "script" and "ld+json" in node.attrs.get("type", ""):
            raw = "".join(c for c in node.children if isinstance(c, str))
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            items = data.get("@graph", [data]) if isinstance(data, dict) else data
            out.extend(i for i in _as_list(items) if isinstance(i, dict))
    return out


# ---------------------------------------------------------------- list pages


def _card_for(node: Node | None) -> Node | None:
    """The largest element around a picture that still holds only that one
    picture, and has a link: one product's card on a list page."""
    card = None
    cur = node.parent if node else None
    while cur is not None and cur.tag not in ("body", "document", "html"):
        if sum(1 for n in cur.walk() if n.tag == "img") > 1:
            break
        if cur.tag == "a" or any(n.tag == "a" and n.attrs.get("href") for n in cur.walk()):
            card = cur
        cur = cur.parent
    return card


def _card_link(card: Node, base: str) -> str | None:
    host = urllib.parse.urlsplit(base).netloc
    links = [card] if card.tag == "a" else []
    links += [n for n in card.walk() if n.tag == "a" and n is not card]
    for a in links:
        href = a.attrs.get("href", "")
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        url = urllib.parse.urljoin(base, href)
        parts = urllib.parse.urlsplit(url)
        if (
            parts.netloc == host
            and not parts.path.lower().endswith(IMAGE_EXT)
            and url.split("#")[0] != base.split("#")[0]
        ):
            return url.split("#")[0]
    return None


def _products(cands: list[Candidate], base: str) -> list[dict]:
    """Products on a list page: one picture, one link and a short text each."""
    products, seen = [], set()
    for cand in cands:
        if cand.node is None or cand.node.tag not in ("img", "source"):
            continue
        card = _card_for(cand.node)
        if card is None:
            continue
        link = _card_link(card, base)
        if not link or link in seen:
            continue
        seen.add(link)
        text = card.text()
        for word in ("details", "add to enquiry", "add to cart", "view", "more"):
            text = re.sub(rf"\b{word}\b", " ", text, flags=re.I)
        text = " ".join(text.split())[:80] or cand.label or _name_from_url(cand.url)["name"] or ""
        code = card.attrs.get("id") if details.is_code(card.attrs.get("id", "").upper()) else None
        first = text.split(" ", 1)[0]
        if not code and details.is_code(first.upper()) and re.search(r"\d", first):
            code = details.tidy_code(first)
        if code and text.upper().startswith(code.upper()):
            text = text[len(code) :].strip(" -")
        products.append({"title": text, "code": code, "link": link, "thumb": cand.url})
    return products if len(products) >= 4 else []


# ---------------------------------------------------------------- details


_FILE_NOISE = re.compile(
    r"^(?:\d+px|\d+x\d+|px|web|compression|actual|size|thumb|thumbnail|large|small|medium|full|hires|final|copy|img|image|scaled|\d+)$",
    re.I,
)


def _name_from_url(url: str) -> dict:
    """Code and name from a picture's file name: M30104_Papilla_Beech_1220px.jpg."""
    stem = os.path.splitext(os.path.basename(urllib.parse.urlsplit(url).path))[0]
    stem = urllib.parse.unquote(stem)
    tokens = [t for t in re.split(r"[_\s]+|-(?=[A-Za-z]{3,})", stem) if t]
    tokens = [t for t in tokens if not _FILE_NOISE.match(t)]
    code = None
    if tokens and details.is_code(tokens[0]) and re.search(r"\d", tokens[0]):
        code = details.tidy_code(tokens.pop(0))
    name = details.tidy_name(" ".join(tokens)) if tokens else None
    return {"code": code, "name": name if name and not re.search(r"\d{3,}", name) else None}


def _page_title(root: Node) -> str | None:
    for node in root.walk():
        if node.tag == "h1" and node.text():
            return node.text()[:120]
    for node in root.walk():
        if (
            node.tag == "meta"
            and node.attrs.get("property") == "og:title"
            and node.attrs.get("content")
        ):
            return node.attrs["content"][:120]
    for node in root.walk():
        if node.tag == "title" and node.text():
            return node.text()[:120]
    return None


def _product_details(root: Node, page_url: str) -> dict:
    text = root.text()
    info: dict = {
        "sizes_mm": details.sizes_mm(text),
        "thickness_mm": details.thickness_mm(text),
        "finish": details.finish(text),
    }
    for data in _json_ld(root):
        if str(data.get("@type", "")).lower() == "product":
            info["name"] = data.get("name")
            info["code"] = data.get("sku") or data.get("mpn")
            break
    info.setdefault("name", _page_title(root))
    slug = _name_from_url(page_url)
    info["code"] = info.get("code") or slug["code"]
    info["supplier"] = urllib.parse.urlsplit(page_url).netloc.removeprefix("www.")
    return info


# ---------------------------------------------------------------- download


def _download_image(url: str, out_dir: str, referer: str) -> dict | None:
    for candidate in [*original_urls(url), url]:
        try:
            body, ctype, final = _get(candidate, MAX_IMAGE_BYTES, "image/*", referer)
        except SupplierError as exc:
            log.info("picture %s: %s", candidate, exc)
            continue
        if "html" in ctype:
            continue
        try:
            with Image.open(io.BytesIO(body)) as img:
                img.load()
                size, fmt = img.size, (img.format or "png").lower()
        except Exception:  # noqa: BLE001 - not a picture we can read
            continue
        if min(size) < MIN_SIDE_PX:
            return None
        ext = {"jpeg": "jpg", "mpo": "jpg"}.get(fmt, fmt)
        path = os.path.join(out_dir, f"web-{uuid.uuid4().hex[:10]}.{ext}")
        with open(path, "wb") as fh:
            fh.write(body)
        return {"url": final, "path": path, "width": size[0], "height": size[1], "bytes": len(body)}
    return None


def _thumbnail(url: str, referer: str, size: int) -> Image.Image | None:
    try:
        body, ctype, _final = _get(url, MAX_IMAGE_BYTES, "image/*", referer)
        img = Image.open(io.BytesIO(body))
        img.draft("RGB", (size, size))
        img = img.convert("RGB")
        img.thumbnail((size, size))
        return img
    except (SupplierError, OSError, ValueError) as exc:
        log.info("thumbnail %s: %s", url, exc)
        return None


def thumbnails(urls: list[str], referer: str, size: int = 160, job: Job = NO_JOB) -> list:
    """Small pictures for a list page's products, downloaded side by side."""
    out: list = [None] * len(urls)
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(_thumbnail, u, referer, size): i for i, u in enumerate(urls)}
        for done, fut in enumerate(cf.as_completed(futures)):
            job.progress(0.3 + 0.7 * done / len(futures), "downloading pictures")
            out[futures[fut]] = fut.result()
    return out


def _download_all(cands: list[Candidate], out_dir: str, referer: str, job: Job) -> list[dict]:
    os.makedirs(out_dir, exist_ok=True)
    cands = sorted(cands, key=lambda c: -c.rank)[:MAX_IMAGES]
    results: list[dict | None] = [None] * len(cands)
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        futures = {
            pool.submit(_download_image, c.url, out_dir, referer): i for i, c in enumerate(cands)
        }
        for done, fut in enumerate(cf.as_completed(futures)):
            job.progress(0.2 + 0.75 * done / len(futures), "downloading pictures")
            i = futures[fut]
            try:
                results[i] = fut.result()
            except Exception as exc:  # noqa: BLE001 - one bad picture should not stop the rest
                log.info("picture failed: %s", exc)
    pictures, seen = [], set()
    for cand, res in zip(cands, results, strict=True):
        if res is None or res["url"] in seen:
            continue
        seen.add(res["url"])
        from_name = _name_from_url(res["url"])
        pictures.append(
            {
                **res,
                "label": cand.label,
                "rank": cand.rank,
                **{f"file_{k}": v for k, v in from_name.items()},
            }
        )
    # Biggest and most likely first.
    for pic in pictures:
        if _SCENE_WORDS.search(urllib.parse.urlsplit(pic["url"]).path):
            pic["rank"] = -1
    pictures.sort(key=lambda p: (-p["rank"], -(p["width"] * p["height"])))
    return pictures


# ---------------------------------------------------------------- entry points


def read_page(url: str, out_dir: str, job: Job = NO_JOB, download: bool = True) -> dict:
    """A list page gives its products; a product page gives its pictures and details."""
    url = _check_url(url)
    job.progress(0.05, "reading the page")
    body, ctype, final = _get(url, MAX_PAGE_BYTES, "text/html,application/xhtml+xml,*/*;q=0.8")
    if ctype.startswith("image/"):
        raise SupplierError("That link is a picture: save it and use Import a picture instead")
    if "pdf" in ctype:
        raise SupplierError("That link is a PDF: download it and use Open a PDF catalogue instead")
    root = parse_html(_decode(body, ctype))
    cands = _image_candidates(root, final)
    products = _products(cands, final)
    info = _product_details(root, final)
    # A product page may also show other products (related, menus); it still
    # counts as a product page when it offers its own large picture.
    main = [c for c in cands if c.rank >= 3]
    if products and not main:
        return {
            "kind": "list",
            "url": final,
            "title": _page_title(root),
            "products": products,
            "supplier": info["supplier"],
        }
    if not cands:
        raise SupplierError(
            "No pictures found on that page. It may build them with scripts; "
            "save a picture or screenshot and import that instead."
        )
    if products:  # leave out the other products' thumbnails
        linked = {p["thumb"] for p in products}
        cands = [c for c in cands if c.url not in linked]
    pictures = _download_all(cands, out_dir, final, job) if download else []
    if download and not pictures:
        raise SupplierError("The pictures on that page could not be downloaded")
    for pic in pictures:
        size = (pic["width"], pic["height"])
        pic["width_mm"] = (
            details.width_for_image(size, info["sizes_mm"]) if pic["rank"] >= 0 else None
        )
    best = pictures[0] if pictures else {}
    info["code"] = info.get("code") or best.get("file_code")
    if best.get("file_name") and (
        not info.get("name") or info["name"].lower() in ("", info["supplier"].split(".")[0])
    ):
        info["name"] = best["file_name"]
    code, name = info.get("code"), info.get("name")
    if code and name and name.upper().startswith(code.upper()):  # "T5-7200-E Walnut Supreme"
        info["name"] = name[len(code) :].strip(" -–") or name
    return {"kind": "product", "url": final, **info, "pictures": pictures}


def read_products(
    links: list[str], out_dir: str, job: Job = NO_JOB, pause_s: float = 0.4
) -> list[dict]:
    """Several product pages from a list page, one after another (politely)."""
    results = []
    for i, link in enumerate(links):
        job.check()
        job.progress(i / max(1, len(links)), f"product {i + 1} of {len(links)}")
        try:
            page = read_page(link, out_dir)
            if page["kind"] != "product":
                raise SupplierError("this is a collection, not a product: open it with Open")
            results.append({"ok": True, **page})
        except SupplierError as exc:
            results.append({"ok": False, "url": link, "error": str(exc)})
        if i + 1 < len(links):
            time.sleep(pause_s)
    return results
