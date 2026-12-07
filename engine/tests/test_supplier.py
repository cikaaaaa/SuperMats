"""Supplier import: swatch finding, labels, PDF pages and product pages."""

from __future__ import annotations

import functools
import http.server
import threading

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from supermats_engine import handlers
from supermats_engine.supplier import SupplierError, catalog, details, ocr, pdf, regions, web

BG = (16, 19, 24)


def catalogue_page(labels: bool = True) -> Image.Image:
    """A dark catalogue page: 2 rows x 3 swatches with labels, one swatch nearly black."""
    rng = np.random.default_rng(3)
    page = Image.new("RGB", (600, 720), BG)
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=13)
    colors = [
        (200, 170, 120),
        (120, 80, 50),
        (30, 26, 22),
        (220, 220, 215),
        (90, 110, 130),
        (170, 40, 40),
    ]
    for i, color in enumerate(colors):
        x, y = 50 + (i % 3) * 180, 100 + (i // 3) * 260
        noise = rng.normal(0, 6, (110, 150, 3))
        sw = np.clip(np.asarray(color, float) + noise, 0, 255).astype("uint8")
        page.paste(Image.fromarray(sw), (x, y))
        if labels:
            draw.text((x, y + 116), f"A5-28{i}{i}", fill=(200, 200, 200), font=font)
            draw.text((x, y + 132), f"OAK NUMBER {i}", fill=(200, 200, 200), font=font)
    draw.text((380, 30), "WOODGRAIN", fill=(230, 230, 230), font=font)
    return page


def test_finds_swatches_in_reading_order_including_dark_one():
    boxes = regions.find_swatches(np.asarray(catalogue_page()))
    assert len(boxes) == 6
    for i, box in enumerate(boxes):
        x, y = 50 + (i % 3) * 180, 100 + (i // 3) * 260
        assert abs(box.x0 - x) <= 4 and abs(box.y0 - y) <= 4
        assert abs(box.width - 150) <= 8 and abs(box.height - 110) <= 8  # labels not included


def test_full_page_photo_is_not_a_swatch():
    photo = (np.random.default_rng(1).random((400, 300, 3)) * 255).astype("uint8")
    assert regions.find_swatches(photo) == []


def test_components_counts_separate_regions():
    mask = np.zeros((10, 10), bool)
    mask[1:3, 1:3] = True
    mask[5:9, 4:6] = True
    mask[3, 3] = True  # touches the first one diagonally
    comps = sorted(regions.components(mask))
    assert comps == [(1, 1, 4, 4, 5), (4, 5, 6, 9, 8)]


def test_straighten_makes_a_rectangle():
    img = Image.new("RGB", (200, 200), "white")
    out = catalog.straighten(img, [[20, 30], [180, 20], [170, 160], [30, 170]])
    assert out.width == pytest.approx(160, abs=2) and out.height == pytest.approx(140, abs=2)
    with pytest.raises(ValueError):
        catalog.straighten(img, [[0, 0], [2, 0], [2, 2], [0, 2]])


def test_crop_is_clamped_to_the_picture():
    img = Image.new("RGB", (100, 80))
    assert catalog.crop(img, [90, 70, 50, 50]).size == (10, 10)


# ---------------------------------------------------------------- details


def test_sizes_thickness_and_finish():
    text = "Sizes: 2440mm x 1220mm • Finish: Moderas [MD] • Thickness: 0.7mm. Tile 60 x 60 cm"
    assert details.sizes_mm(text) == [(2440.0, 1220.0), (600.0, 600.0)]
    assert details.thickness_mm(text) == 0.7
    assert details.finish(text) == "Moderas [MD]"


def test_width_follows_matching_sheet_shape():
    sheets = [(2440.0, 1220.0)]
    assert details.width_for_image((1220, 2440), sheets) == 1220
    assert details.width_for_image((2440, 1220), sheets) == 2440
    assert details.width_for_image((600, 300), [(600.0, 600.0)]) is None


def test_label_lines_and_codes():
    label = details.label_from_lines(["E3:960B.vb", "NEW", "NATURAL WHITBY"])
    assert label == {"code": "E3-9608-VB", "name": "Natural Whitby"}
    assert details.label_from_lines(["DARK WENGA"]) == {"code": None, "name": "Dark Wenga"}
    assert details.title_for(None, None) == "Supplier material"


# ---------------------------------------------------------------- labels (OCR)

needs_ocr = pytest.mark.skipif(not ocr.available(), reason="text reading models or runtime missing")


@needs_ocr
def test_scan_reads_codes_under_swatches():
    found = catalog.scan(catalogue_page())
    assert len(found["swatches"]) == 6
    codes = [s["code"] or "" for s in found["swatches"]]
    # Small printed text: most codes must be read, and each one under its own swatch.
    good = sum(1 for i, c in enumerate(codes) if c.endswith(f"28{i}{i}"))
    assert good >= 4, codes
    assert found["category"] == "Woodgrain"


def test_scan_uses_given_text_instead_of_reading():
    text = [
        ocr.TextLine(50, 216, 120, 228, "M30104", 1.0),
        ocr.TextLine(50, 232, 140, 244, "PAPILLA BEECH", 1.0),
    ]
    found = catalog.scan(catalogue_page(labels=False), text)
    assert found["swatches"][0]["title"] == "M30104 Papilla Beech"
    assert found["swatches"][1]["code"] is None


# ---------------------------------------------------------------- PDF


@pytest.fixture
def catalogue_pdf(tmp_path):
    path = tmp_path / "catalogue.pdf"
    catalogue_page().save(
        path,
        "PDF",
        resolution=72,
        save_all=True,
        append_images=[Image.new("RGB", (600, 720), "white")],
    )
    return str(path)


def test_pdf_pages_render_at_their_own_resolution(catalogue_pdf):
    assert pdf.page_count(catalogue_pdf) == 2
    page = pdf.render_page(catalogue_pdf, 0)
    assert page.image.size == (600, 720)
    assert page.text == []
    with pytest.raises(SupplierError):
        pdf.render_page(catalogue_pdf, 5)


def test_pdf_handlers_scan_and_extract(catalogue_pdf, tmp_path):
    info = handlers.supplier_pdf({"src": catalogue_pdf})
    assert info["pages"] == 2 and info["thumbs"][0].startswith("data:image/")
    scan = handlers.supplier_scan({"src": catalogue_pdf, "page": 0, "out_dir": str(tmp_path)})
    assert len(scan["swatches"]) == 6
    box = scan["swatches"][2]["box"]
    out = handlers.supplier_extract(
        {"src": scan["page_src"], "box": box, "out_dir": str(tmp_path), "enlarge": "basic"}
    )
    assert (out["width"], out["height"]) == (box[2] * 4, box[3] * 4)
    with Image.open(out["path"]) as img:
        assert np.asarray(img).mean() < 60  # the dark swatch, not the page


def test_bad_pdf_is_a_user_error(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(SupplierError):
        pdf.page_count(str(bad))


# ---------------------------------------------------------------- web pages


def test_original_urls_for_common_shops():
    assert web.original_urls(
        "https://x.my/storage/16264/conversions/M30104_Papilla_1220px-compression.jpg"
    ) == ["https://x.my/storage/16264/M30104_Papilla_1220px.jpg"]
    assert web.original_urls(
        "https://v.my/images/com_hikashop/upload/thumbnails/200x350fsO/a7-7803-f.jpg"
    ) == ["https://v.my/images/com_hikashop/upload/a7-7803-f.jpg"]
    assert web.original_urls("https://w.com/wp-content/uploads/oak-300x200.jpg") == [
        "https://w.com/wp-content/uploads/oak.jpg"
    ]
    assert web.original_urls("https://w.com/a/plain.jpg") == []


def test_name_from_file_name():
    assert web._name_from_url("https://x/M30104_Papilla_Beech_1220px-compression.jpg") == {
        "code": "M30104",
        "name": "Papilla Beech",
    }


def test_bad_addresses():
    with pytest.raises(SupplierError):
        web.read_page("ftp://example.com/x", "/tmp")
    with pytest.raises(SupplierError):
        web.read_page("http://127.0.0.1:9/none", "/tmp")


@pytest.fixture
def site(tmp_path):
    """A small supplier site: a list page and one product page."""
    root = tmp_path / "site"
    (root / "storage/1/conversions").mkdir(parents=True)
    (root / "storage/2/conversions").mkdir(parents=True)
    rng = np.random.default_rng(0)
    big = Image.fromarray((rng.random((1000, 500, 3)) * 255).astype("uint8"))
    big.save(root / "storage/1/M30104_Papilla_Beech_1220px.jpg")
    big.resize((150, 300)).save(
        root / "storage/1/conversions/M30104_Papilla_Beech_1220px-compression.jpg"
    )
    items = []
    for i in range(5):
        Image.new("RGB", (200, 200), (i * 40, 90, 60)).save(
            root / f"storage/2/conversions/M3010{i}_Oak_200px-compression.jpg"
        )
        items.append(
            f'<li id="M3010{i}"><a href="/p/{i}">'
            f'<img src="/storage/2/conversions/M3010{i}_Oak_200px-compression.jpg"></a>'
            f'<span>Oak {i}</span><a href="/p/{i}">details</a></li>'
        )
    head = (
        '<html><head><title>Shop</title><meta property="og:image" content="/og-cover.jpg">'
        '</head><body><img src="/logo.png">'
    )
    (root / "list.html").write_text(head + "<ul>" + "".join(items) + "</ul></body></html>")
    (root / "product.html").write_text(
        head + "<h1>Papilla Beech</h1>"
        '<a href="/storage/1/conversions/M30104_Papilla_Beech_1220px-compression.jpg">'
        "Download design</a>"
        "<p>Sizes: 2440mm x 1220mm • Thickness: 0.7mm</p><ul>"
        + "".join(items)
        + "</ul></body></html>"
    )
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a: None  # type: ignore[attr-defined]
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_list_page_gives_products(site, tmp_path):
    page = handlers.supplier_web({"url": f"{site}/list.html", "out_dir": str(tmp_path)})
    assert page["kind"] == "list"
    assert [p["code"] for p in page["products"]] == [f"M3010{i}" for i in range(5)]
    assert page["products"][2]["title"] == "Oak 2"
    assert page["products"][0]["link"] == f"{site}/p/0"
    assert page["products"][0]["preview"].startswith("data:image/")


def test_product_page_gives_original_picture_and_real_width(site, tmp_path):
    page = handlers.supplier_web({"url": f"{site}/product.html", "out_dir": str(tmp_path)})
    assert page["kind"] == "product"
    assert page["name"] == "Papilla Beech" and page["code"] == "M30104"
    assert page["thickness_mm"] == 0.7
    best = page["pictures"][0]
    assert best["url"].endswith(
        "/storage/1/M30104_Papilla_Beech_1220px.jpg"
    )  # the original, not the copy
    assert (best["width"], best["height"]) == (500, 1000)
    assert best["width_mm"] == 1220
    assert all("200px" not in p["url"] for p in page["pictures"])  # other products left out


def test_many_products_keep_only_the_best_picture(site, tmp_path):
    out = handlers.supplier_web_many(
        {"links": [f"{site}/product.html", f"{site}/missing.html"], "out_dir": str(tmp_path)}
    )
    ok, missing = out["products"]
    assert ok["ok"] and len(ok["pictures"]) == 1
    assert not missing["ok"] and "404" in missing["error"]


@needs_ocr
def test_self_check_passes():
    result = handlers.supplier_test({})
    assert result["ok"], result


def test_label_reading_mistakes_are_corrected():
    assert details.tidy_code("AI-1108") == "A1-1108"
    assert details.tidy_code("AZ-5071") == "A2-5071"
    assert details.tidy_code("T5-7200-E") == "T5-7200-E"
    assert details.tidy_code("AB-1200") == "AB-1200"  # real letters stay
    assert details.tidy_code("MM5-8885") == "MM5-8885"
    assert details.tidy_name("CREYWHITBY") == "Grey Whitby"
    assert details.tidy_name("IRMAKPRIMEVALTEAK") == "Irmak Primeval Teak"
    assert details.tidy_name("LIME CREEN") == "Lime Green"
    assert details.tidy_name("XYLOSMA") == "Xylosma"


def test_list_codes_from_titles_and_backgrounds_skipped():
    root = web.parse_html(
        "<ul>"
        + "".join(
            f'<li><a href="/p/{i}"><img src="/t/{i}.jpg"></a>'
            f'<a href="/p/{i}">T5-720{i}-E Walnut</a></li>'
            for i in range(4)
        )
        + '</ul><img src="/images/plain-bg.jpg">'
    )
    cands = web._image_candidates(root, "https://v.my/list")
    assert all("bg" not in c.url for c in cands)
    products = web._products(cands, "https://v.my/list")
    assert products[1]["code"] == "T5-7201-E" and products[1]["title"] == "Walnut"
