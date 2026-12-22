"""Optional end-to-end check. Run python -m tools.browser_smoke after installing Playwright."""

from __future__ import annotations

import argparse
import json
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from pathlib import Path
from queue import Empty
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from packready.bundle import MANIFEST_NAME
from packready.ui import Dashboard, Session


@contextmanager
def running_app():
    session = Session()
    with Dashboard(session) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield server, session
        finally:
            session.cancel.set()
            server.shutdown()
            thread.join(timeout=3)
            if session.worker:
                session.worker.join(timeout=3)


def choose(session, action, selected):
    """Replace only the native file dialog. All files and scan results are real."""
    try:
        requested = session.choices.get(timeout=5)
    except Empty as exc:
        raise AssertionError(f"Expected {action} picker") from exc
    assert requested == action
    session.choose(requested, lambda _: selected)


def check_width(page):
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
        "Horizontal overflow"
    )


def check_inventory_paths(page, session, folder):
    root = folder / "Keyboard paths"
    paths = [
        "research/field-season-2026/day-one/photos/cover.jpg",
        "research/field-season-2026/day-two/photos/cover.jpg",
    ]
    for name in paths:
        image = root / name
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(b"synthetic")
    page.get_by_role("button", name="Open folder").click()
    choose(session, "choose", root)
    expect(page.locator("#project")).to_have_text(root.name)
    page.locator('[data-tab="files"]').click()
    rows = page.locator(".row")
    expect(rows).to_have_count(2)
    for width in (390, 1300):
        page.set_viewport_size({"width": width, "height": 900})
        page.locator("#search").focus()
        for name in paths:
            for _ in range(20):
                page.keyboard.press("Tab")
                if page.locator(".row:focus").count():
                    break
            row = page.get_by_role("button", name=f"cover.jpg {name} · 9 bytes", exact=False)
            expect(row).to_be_focused()
            path = row.locator(".file-sub")
            expect(path).to_contain_text(name)
            expect(path).to_have_css("white-space", "normal")
            assert path.evaluate("(el) => el.scrollWidth <= el.clientWidth")
            check_width(page)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("#inspector")).to_be_empty()
    expect(rows.nth(1)).to_be_focused()
    expect(rows.nth(1).locator(".file-sub")).to_have_css("white-space", "normal")
    page.get_by_role("button", name=f"cover.jpg {paths[1]} · 9 bytes", exact=False).click()
    dialog = page.get_by_role("dialog", name="File details")
    expect(dialog).to_contain_text(paths[1])
    expect(dialog).to_contain_text("9 bytes")
    dialog.get_by_role("button", name="Close dialog").click()
    page.set_viewport_size({"width": 1300, "height": 900})
    search = page.locator("#search")
    search.fill("cover")
    page.locator("#filter").select_option("local")
    page.locator("#file-sort").select_option("size")
    (root / "cover-new.jpg").write_bytes(b"x" * 22)
    (root / "unrelated.jpg").write_bytes(b"x" * 40)
    page.locator("#rescan").click()
    expect(page.locator("#file-summary")).to_have_text("3 files / 40 bytes")
    expect(search).to_have_value("cover")
    expect(page.locator("#filter")).to_have_value("local")
    expect(page.locator("#file-sort")).to_have_value("size")
    expect(rows.first).to_have_attribute("title", "cover-new.jpg")


def search_with_shortcut(page, previous, replacement):
    search = page.locator("#search")
    search.fill(previous)
    page.locator('#tabs button[aria-pressed="true"]').focus()
    page.keyboard.press("/")
    expect(search).to_be_focused()
    page.keyboard.type(replacement)
    expect(search).to_have_value(replacement)


def save_screen(page, destination, name):
    if destination:
        destination.mkdir(parents=True, exist_ok=True)
        page.evaluate("document.fonts.ready")
        page.screenshot(path=destination / f"{name}.png", full_page=True, animations="disabled")


def download_checklist(page):
    page.locator("#export").click()
    with page.expect_download(timeout=8000) as result:
        page.locator("#save-text").click()
    return result.value.path().read_text(encoding="utf-8")


def check_reference_locations(page, session, folder):
    root = folder / "Repeated references"
    root.mkdir()
    (root / "notes.md").write_text(
        "![map](map.png)\n" * 41 + "![trail](trail.png)\n" * 39 + "![trail](trail.png) " * 2,
        encoding="utf-8",
    )
    page.get_by_role("button", name="Open folder").click()
    choose(session, "choose", root)
    expect(page.locator("#project")).to_have_text(root.name)
    expect(page.locator('[data-tab="fixes"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#search")).to_have_value("")
    expect(page.locator("#file-sort")).to_have_value("name")
    details = page.locator("#inspector")
    notice = "41 references in total. Showing the first 40 locations."
    expect(details).to_contain_text(notice)
    expect(details.locator(".location")).to_have_count(40)
    page.locator(".row").filter(has_text="trail.png").click()
    expect(details).to_contain_text("41 references in total.")
    expect(details).not_to_contain_text("Showing the first")
    assert download_checklist(page).count(notice) == 1

    def check_locations(articles):
        truncated = articles.filter(has_text="map.png")
        complete = articles.filter(has_text="trail.png")
        expect(truncated.get_by_text(notice, exact=True)).to_have_count(1)
        expect(complete).not_to_contain_text("Showing the first")
        for article, start in ((truncated, 1), (complete, 42)):
            locations = article.locator("p").filter(has_text="notes.md:")
            expect(locations).to_have_text([f"notes.md:{line}" for line in range(start, start + 40)])

    check_print(page, (), ("map.png", "trail.png"), check_locations)


def check_print(page, coverage, findings, check_articles=None):
    page.emulate_media(media="print")
    page.evaluate("window.dispatchEvent(new Event('beforeprint'))")
    try:
        report = page.locator("#print-view")
        expect(report).to_be_visible()
        expect(page.locator(".workspace")).to_be_hidden()
        expect(page.locator(".actions")).to_be_hidden()
        expect(page.locator("body")).to_have_css("background-color", "rgb(255, 255, 255)")
        expect(report).to_have_css("color", "rgb(0, 0, 0)")
        for text in coverage:
            expect(report).to_contain_text(text)
        articles = report.locator("article")
        expect(articles).to_have_count(len(findings))
        for title in findings:
            expect(articles.filter(has_text=title)).to_have_count(1)
        if check_articles is not None:
            check_articles(articles)
        assert page.pdf(format="A4").startswith(b"%PDF-")
    finally:
        page.evaluate("window.dispatchEvent(new Event('afterprint'))")
        page.emulate_media(media="screen")
    expect(page.locator("#print-view")).to_be_empty()


def run(browser, folder, screenshots):
    inventory = folder / "Plain text only"
    inventory.mkdir()
    (inventory / "readme.txt").write_text("Synthetic notes", encoding="utf-8")
    (inventory / "node_modules").mkdir()
    project = folder / "Travel rehearsal"
    project.mkdir()
    (project / "index.md").write_text(
        "# Day 1\n\n![view](missing.png)\n[notes](notes.md)\n",
        encoding="utf-8",
    )
    (project / "notes.md").write_text("Bring a map.", encoding="utf-8")
    for i in range(45):
        (project / f"note-{i:02}.txt").write_text("Synthetic data", encoding="utf-8")

    (project / "note-44.txt").write_bytes(b"x" * 320)

    with running_app() as (server, session):
        ctx = browser.new_context(viewport={"width": 1420, "height": 962}, color_scheme="light")
        page = ctx.new_page()
        page.set_default_timeout(6500)
        errors = []
        requests = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: requests.append(request.url))
        page.goto(server.url + "/#" + server.key)
        expect(page.get_by_role("heading", name="Ready to go offline?")).to_be_visible()
        help_button = page.get_by_role("button", name="How PackReady works")
        help_button.focus()
        page.keyboard.press("/")
        expect(help_button).to_be_focused()
        check_width(page)
        save_screen(page, screenshots, "welcome")
        page.get_by_role("button", name="Try a sample").click()
        expect(page.get_by_role("heading", name="4 blockers to fix")).to_be_visible()
        expect(page.locator("#inspector")).to_contain_text("Hut notes.md")
        save_screen(page, screenshots, "report")
        page.get_by_role("button", name="Switch to dark mode").click()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        save_screen(page, screenshots, "report-dark")
        search = page.locator("#search")
        fixes = page.locator("#fix-summary")
        expect(fixes).to_have_attribute("role", "status")
        expect(fixes).to_have_attribute("aria-live", "polite")
        total = fixes.inner_text()
        expect(fixes).to_contain_text("findings")
        search_with_shortcut(page, "previous text", "Contour")
        expect(fixes).to_have_text("1 finding")
        page.keyboard.press("/")
        expect(search).to_have_value("Contour/")
        for query, message in (
            ("Contour", "1 finding"),
            ("nonexistent-asset", "No matching findings"),
            ("", total),
        ):
            search.fill(query)
            expect(fixes).to_have_text(message)
            expect(search).to_be_focused()
        search.fill("nonexistent-asset")
        expect(fixes).to_have_text("No matching findings")
        check_print(page, (
            "Scan coverage", "Sources parsed: 7", "Markdown & Obsidian (3)",
            "Resolved references: 7 of 14", "Excluded entries: 0", "node_modules",
        ), ("Contour map.pdf", "North pass.jpg", "radar.png", "Wind at the pass.flac",
            "notes/camp list.md"))
        expect(search).to_have_value("nonexistent-asset")
        expect(fixes).to_have_text("No matching findings")
        page.locator("#search").fill("camp list")
        expect(page.locator(".row")).to_have_count(1)
        page.locator("#search").fill("")
        issue_filter = page.locator("#filter")
        issue_filter.select_option("missing")
        expect(page.locator(".row")).to_have_count(2)
        clear_search = page.get_by_role("button", name="Clear search")
        for width, theme in ((1420, "dark"), (390, "light")):
            page.set_viewport_size({"width": width, "height": 962})
            if page.locator("html").get_attribute("data-theme") != theme:
                page.get_by_role("button", name=f"Switch to {theme} mode").click()
            expect(clear_search).to_be_hidden()
            search.fill("nonexistent-asset")
            expect(fixes).to_have_text("No matching findings")
            expect(clear_search).to_be_visible()
            search.press("Tab")
            expect(clear_search).to_be_focused()
            clear_search.press("Enter")
            expect(search).to_have_value("")
            expect(search).to_be_focused()
            expect(issue_filter).to_have_value("missing")
            expect(page.locator(".row")).to_have_count(2)
            expect(clear_search).to_be_hidden()
            check_width(page)
        page.set_viewport_size({"width": 1420, "height": 962})
        page.get_by_role("button", name="Switch to dark mode").click()
        details = page.get_by_role("button", name="Scan details")
        details.click()
        expect(page.locator("#scan-details")).to_contain_text("Markdown & Obsidian")
        page.keyboard.press("/")
        expect(details).to_be_focused()
        page.locator('[data-tab="fixes"]').click()
        help_button.click()
        help_dialog = page.get_by_role("dialog", name="How PackReady works")
        expect(help_dialog).to_contain_text("Press / on Fix list or Files")
        page.keyboard.press("/")
        expect(help_dialog.get_by_role("button", name="Close dialog")).to_be_focused()
        help_dialog.get_by_role("button", name="Close dialog").click()
        page.locator("#export").click()
        page.locator("#bundle").click()
        expect(page.get_by_role("dialog")).to_contain_text("no blockers")
        page.keyboard.press("Escape")
        for width in (320, 390, 768, 801, 1024):
            page.set_viewport_size({"width": width, "height": 844})
            check_width(page)
        page.set_viewport_size({"width": 390, "height": 844})
        save_screen(page, screenshots, "mobile")
        page.get_by_role("button", name="camp list.md", exact=False).click()
        expect(page.get_by_role("dialog")).to_contain_text("On disk: notes/Camp list.md")
        page.get_by_role("button", name="Close dialog").click()
        page.set_viewport_size({"width": 1300, "height": 900})
        page.get_by_role("button", name="Open folder").click()
        choose(session, "choose", inventory)
        expect(page.locator("#verdict")).to_have_text("File inventory complete")
        check_print(page, (
            "Scan coverage", "Sources parsed: 0", "Resolved references: 0 of 0",
            "Excluded entries: 1", "node_modules",
            "Inventory only. Dependencies inside these files were not checked.",
        ), ())
        check_inventory_paths(page, session, folder)
        check_reference_locations(page, session, folder)
        page.get_by_role("button", name="Open folder").click()
        choose(session, "choose", project)
        expect(page.locator("#verdict")).to_have_text("1 blocker to fix")
        page.locator('[data-tab="files"]').click()
        summary = page.locator("#file-summary")
        total_bytes = sum(path.stat().st_size for path in project.iterdir())
        total = page.evaluate("n => new Intl.NumberFormat().format(n)", total_bytes)
        expect(summary).to_have_text(f"47 files / {total} bytes")
        search_with_shortcut(page, "previous text", "note-")
        expect(summary).to_have_text("45 files / 936 bytes")
        sort = page.get_by_role("combobox", name="Sort files")
        largest = page.locator('.row[title="note-44.txt"]')
        expect(largest).to_have_count(0)
        expect(sort).to_have_value("name")
        sort.focus()
        sort.press("End")
        expect(sort).to_have_value("size")
        expect(page.locator(".row").first).to_have_attribute("title", "note-44.txt")
        expect(page.locator(".row").nth(1)).to_have_attribute("title", "note-00.txt")
        expect(summary).to_have_text("45 files / 936 bytes")
        sort.press("Home")
        expect(page.locator(".row").first).to_have_attribute("title", "note-00.txt")
        expect(largest).to_have_count(0)
        page.set_viewport_size({"width": 390, "height": 844})
        check_width(page)
        expect(sort).to_be_visible()
        sort.select_option("size")
        expect(page.locator(".row").first).to_have_attribute("title", "note-44.txt")
        save_screen(page, screenshots, "file-sort-mobile")
        sort.select_option("name")
        page.get_by_role("button", name="Switch to light mode").click()
        expect(summary).to_be_visible()
        check_width(page)
        page.set_viewport_size({"width": 1300, "height": 900})
        page.locator("#search").fill("no-such-file")
        expect(summary).to_have_text("No matching files")
        page.locator("#search").fill("")
        expect(summary).to_have_text(f"47 files / {total} bytes")
        page.locator('[data-tab="fixes"]').click()
        expect(summary).to_be_hidden()
        expect(sort).to_be_hidden()
        page.locator('[data-tab="files"]').click()
        expect(page.locator(".row")).to_have_count(40)
        page.locator("#next").click()
        expect(page.locator(".row")).to_have_count(7)
        page.locator("#prev").click()
        expect(page.locator(".row")).to_have_count(40)
        (project / "missing.png").write_bytes(b"restored fixture")
        page.get_by_role("button", name="Rescan").click()
        expect(page.locator("#verdict")).to_have_text("No blockers found")
        expect(page.locator("#changes")).to_contain_text("1 finding")
        page.locator("#export").click()
        page.locator("#bundle").click()
        page.get_by_role("button", name="Choose destination").click()
        archive = folder / "trip.zip"
        choose(session, "bundle", archive)
        expect(page.locator("#changes")).to_contain_text("48 files verified")
        copy = folder / "Copy"
        with zipfile.ZipFile(archive) as stored:
            assert MANIFEST_NAME in stored.namelist()
            stored.extractall(copy)
        assert "Copy comparison" not in download_checklist(page)
        page.locator("#compare").click()
        page.get_by_role("button", name="Choose the copy").click()
        choose(session, "compare", copy)
        expect(page.locator("#comparison")).to_contain_text("Copy matches")
        checklist = download_checklist(page)
        assert "48 of 48 files matched by SHA-256." in checklist
        assert "Copy matches the original." in checklist
        assert str(copy) not in checklist and str(project) not in checklist
        (copy / "missing.png").write_bytes(b"modified fixture")
        (copy / "notes.md").unlink()
        (copy / "new.txt").write_text("Extra synthetic file.", encoding="utf-8")
        page.locator("#compare").click()
        page.get_by_role("button", name="Choose the copy").click()
        choose(session, "compare", copy)
        expect(page.locator("#comparison")).to_contain_text("1 changed")
        page.locator("#comparison summary").filter(has_text="1 changed").click()
        expect(page.locator("#comparison")).to_contain_text("missing.png")
        checklist = download_checklist(page)
        assert "46 of 48 files matched by SHA-256." in checklist
        assert "\nChanged (1)\n  missing.png\n" in checklist
        assert "\nMissing (1)\n  notes.md\n" in checklist
        assert "\nExtra (1)\n  new.txt\n" in checklist
        assert "Copy matches the original." not in checklist
        assert str(copy) not in checklist and str(project) not in checklist


        page.locator('[data-tab="files"]').click()
        sort.select_option("size")
        for name, suffix in (
            ("save-text", "txt"),
            ("save-json", "json"),
            ("save-html", "html"),
            ("hash", "hashed.json"),
        ):
            page.locator("#export").click()
            with page.expect_download(timeout=8000) as result:
                page.locator("#" + name).click()
                if name == "hash":
                    page.get_by_role("button", name="Hash and export").click()
            destination = folder / ("export." + suffix)
            result.value.save_as(destination)
            assert destination.stat().st_size > 0
        inventory_paths = [file["path"] for file in json.loads((folder / "export.json").read_bytes())["files"]]
        assert inventory_paths == sorted(inventory_paths)
        hashed = json.loads((folder / "export.hashed.json").read_bytes())
        assert len(hashed["files"]) == 48 and all("sha256" in f for f in hashed["files"])
        exported = folder / "export.html"
        assert server.key.encode() not in exported.read_bytes()

        page.reload()
        expect(page.locator("#project")).to_have_text(project.name)
        page.get_by_role("button", name="Quit PackReady").click()
        page.get_by_role("dialog").get_by_role("button", name="Quit PackReady").click()
        expect(page.get_by_role("heading", name="PackReady has stopped")).to_be_visible()
        assert session.exit.is_set()
        assert all(urlsplit(url).netloc == server.host for url in requests if url.startswith("http"))
        requests.clear()
        ctx.set_offline(True)
        page.goto(exported.as_uri())
        expect(page.locator("#project")).to_have_text(project.name)
        page.locator('[data-tab="files"]').click()
        search.fill("note-")
        expect(largest).to_have_count(0)
        sort.select_option("size")
        expect(page.locator(".row").first).to_have_attribute("title", "note-44.txt")
        expect(summary).to_have_text("45 files / 936 bytes")
        clear_search.click()
        expect(search).to_have_value("")
        expect(search).to_be_focused()
        expect(sort).to_have_value("size")
        expect(clear_search).to_be_hidden()
        sort.select_option("name")
        expect(largest).to_have_count(0)
        page.locator('[data-tab="fixes"]').click()
        search.fill("nonexistent-asset")
        expect(fixes).to_have_text("Your fix list is clear")
        expect(search).to_be_focused()
        expect(page.locator("#rescan")).to_be_hidden()
        expect(page.locator("#comparison")).to_contain_text("1 changed")
        page.locator('[data-tab="files"]').click()
        search_with_shortcut(page, "previous text", "missing.png")
        expect(summary).to_have_text("1 file / 16 bytes")
        expect(page.locator(".row")).to_have_count(1)
        expect(page.locator("#inspector")).to_contain_text("SHA-256")
        check_print(page, (
            "Scan coverage", "Sources parsed: 2", "Markdown & Obsidian (2)",
            "Resolved references: 2 of 2", "Excluded entries: 0",
        ), ())
        assert not [url for url in requests if url.startswith("http")], "HTTP request from saved report"
        assert not errors, errors
        ctx.close()
        print(
            "PASS: dashboard, responsive controls, export, print, rescan, archive, compare and offline report"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", help="Installed Chromium channel such as msedge")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.channel)
        try:
            run(browser, Path(tmp), args.screenshots)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
