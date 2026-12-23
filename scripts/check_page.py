"""Drive the real page in a headless browser and save screenshots of synthetic data.

Needs the optional package playwright with a Chromium browser. The project itself does not.
  python scripts/check_page.py [--screenshots FOLDER]
"""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from impact.web.server import make_server  # noqa: E402


class Check:
    def __init__(self, page, folder: Path | None) -> None:
        self.page, self.folder, self.passed = page, folder, 0

    def that(self, name: str, good: bool) -> None:
        if not good:
            raise SystemExit(f"FINDINGS: {name}")
        self.passed += 1
        print("ok ", name)

    def picture(self, name: str) -> None:
        if self.folder:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(self.folder / f"{name}.png"), full_page=True)

    def text(self, place: str) -> str:
        return self.page.locator(place).inner_text()


def impact_view(check: Check) -> None:
    page = check.page
    page.wait_for_selector("#graph .node")
    check.that("18 records are listed", page.locator("#records li").count() == 18)
    check.that("bracket difference is shown", "45" in check.text("#assemblies"))
    page.click("#preview")
    page.wait_for_selector("#outcome table")
    check.that("preview saves nothing", "nothing saved" in check.text("#outcome"))
    check.that("assembly A is still valid after a preview", "Outdated" not in
               check.text("#assemblies"))
    page.click("#apply")
    page.wait_for_function("document.querySelector('#assemblies').innerText.includes('Outdated')")
    boxes = page.locator("#assemblies > div")
    check.that("assembly A is outdated", "Outdated" in boxes.nth(1).inner_text())
    check.that("assembly B stays valid", "Still valid" in boxes.nth(2).inner_text())
    check.picture("1-revision-b")
    page.click("#apply")
    page.wait_for_function("document.querySelectorAll('#assemblies > div')[2]"
                           ".innerText.includes('Outdated')")
    check.that("retiring A makes assembly B outdated", "RETIRED" in boxes.nth(2).inner_text())
    page.locator("#records button", has_text="RELEASE-200").click()
    page.wait_for_function("document.querySelector('#detail').innerText.includes('RELEASE-200')")
    path = check.text("#detail .path >> nth=0")
    check.that("the evidence path crosses three sources", all(
        name in path for name in ("engineering:BRACKET-001", "manufacturing:INSPECTION-020",
                                  "registry:RELEASE-200")))
    page.locator("#detail summary").first.click()
    check.picture("2-release-explained")


def graph_and_filters(check: Check) -> None:
    page = check.page
    before = page.locator("#graph .node").count()
    page.click("#expand")
    page.wait_for_function(f"document.querySelectorAll('#graph .node').length > {before}")
    check.that("neighbors open on demand", True)
    moved = "document.querySelector('#graph > g').getAttribute('transform')"
    old = page.evaluate(moved)
    page.click("#zoom-in")
    zoomed = page.evaluate(moved)
    check.that("zoom works", old != zoomed)
    box = page.locator("#graph").bounding_box()
    page.mouse.move(box["x"] + 6, box["y"] + 6)
    page.mouse.down()
    page.mouse.move(box["x"] + 90, box["y"] + 60)
    page.mouse.up()
    check.that("panning works", page.evaluate(moved) != zoomed)
    page.click("#fit")
    page.locator("#graph .node.chosen").focus()
    first = page.evaluate("document.activeElement.dataset.record")
    page.keyboard.press("ArrowLeft")
    second = page.evaluate("document.activeElement.dataset.record")
    check.that("arrow keys move between records", second and first != second)
    page.keyboard.press("Enter")
    page.wait_for_function("name => document.querySelector('#detail h3').innerText === name",
                           arg=second)
    check.that("Enter opens the record", True)
    check.picture("3-graph")
    page.select_option("#filter-status", "OUTDATED")
    check.that("the status filter works", page.locator("#records li").count() == 6)
    page.fill("#filter-text", "nothing like this")
    check.that("an empty result says so", "No record fits" in check.text("#records"))
    page.fill("#filter-text", "")
    page.select_option("#filter-status", "")
    with page.expect_download() as download:
        page.click("#export-csv")
    saved = Path(download.value.path()).read_text()
    check.that("the CSV export has every record", len(saved.splitlines()) == 19)


def restricted_view(check: Check) -> None:
    page = check.page
    check.that("full access lists the restricted agreement", "PRICE-900" in check.text("#records"))
    page.select_option("#viewer", "public")
    page.wait_for_function("!document.querySelector('#records').innerText.includes('PRICE-900')")
    page.locator("#records button", has_text="QUOTE-300").click()
    page.wait_for_function("document.querySelector('#detail').innerText.includes('QUOTE-300')")
    check.that("hidden evidence is named only as hidden",
               "hidden from this viewer" in check.text("#detail")
               and "PRICE-900" not in page.content())
    check.that("a narrower view cannot apply changes", page.locator("#apply").is_disabled())
    check.picture("4-restricted")
    page.select_option("#viewer", "")
    page.wait_for_function("document.querySelector('#records').innerText.includes('PRICE-900')")


def other_views(check: Check) -> None:
    page = check.page
    page.focus("#tab-impact")
    page.keyboard.press("ArrowRight")
    page.wait_for_selector("#past table")
    page.fill("#as-of", "2026-01-20")
    page.fill("#known", "2026-01-20")
    page.click("#show-past")
    page.wait_for_function("[...document.querySelectorAll('#past tr')].some(row => "
                           "row.innerText.includes('ASSEMBLY-A') && "
                           "row.innerText.includes('Still valid') && "
                           "row.innerText.includes('Outdated'))")
    check.that("the past shows the old answer next to today's", True)
    page.select_option("#history-record", "engineering:ASSEMBLY-B")
    page.wait_for_function("document.querySelector('#timeline').innerText.includes('RETIRED')")
    check.picture("5-history")
    page.fill("#known", "2020-01-01")
    page.click("#show-past")
    page.wait_for_function("document.querySelector('#past').innerText.includes('Nothing was')")
    check.that("a date before all knowledge is empty", True)

    page.click("#tab-identity")
    page.wait_for_selector("#questions form")
    check.that("a decision without a reason is refused", refused(page))
    page.locator("#questions input").first.fill("Label photo shows the bracket number")
    page.locator("#questions button", has_text="Same record").first.click()
    page.wait_for_function("document.querySelector('#questions').innerText.includes('Saved.')")
    check.that("a confirmed match changes the gauge report",
               "GAUGE-REPORT-040: needs review to outdated" in check.text("#questions"))
    check.picture("6-identity")

    page.click("#tab-strategies")
    page.click("#compare")
    page.wait_for_selector("#compared table")
    check.that("all six strategies agree", check.text("#compared").count("Yes") == 6)
    check.picture("7-strategies")


def refused(page) -> bool:
    page.locator("#questions button", has_text="Same record").first.click()
    page.wait_for_function("document.querySelector('#message').innerText.includes('say why')")
    return True


def errors_and_small_screens(check: Check, server) -> None:
    page = check.page
    page.click("#tab-impact")
    page.set_viewport_size({"width": 420, "height": 900})
    page.wait_for_timeout(200)
    check.that("no sideways scrolling on a phone width", page.evaluate(
        "document.documentElement.scrollWidth <= window.innerWidth"))
    page.set_viewport_size({"width": 1440, "height": 900})
    server.shutdown()
    server.server_close()
    page.click("#preview")
    page.wait_for_function("document.querySelector('#message').innerText.includes('not answer')")
    check.that("a stopped server gives a clear message", True)
    check.picture("8-error")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    options = parser.parse_args()
    from playwright.sync_api import sync_playwright

    server = make_server(None, ("public", "restricted"), 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    problems: list[str] = []
    with sync_playwright() as tools:
        browser = tools.chromium.launch()
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        # First with the real content rules, which must not block anything the page needs.
        strict = browser.new_page()
        strict.on("console", lambda line: problems.append(line.text) if line.type == "error"
                  else None)
        strict.goto(address)
        strict.wait_for_selector("#graph .node")
        strict.close()
        # The browser driver needs script evaluation, which those rules forbid.
        page = browser.new_page(viewport={"width": 1440, "height": 900}, bypass_csp=True)
        page.set_default_timeout(8000)
        page.on("pageerror", lambda problem: problems.append(str(problem)))
        page.goto(address)
        check = Check(page, options.screenshots)
        impact_view(check)
        graph_and_filters(check)
        restricted_view(check)
        other_views(check)
        errors_and_small_screens(check, server)
        check.that(f"no script errors {problems}", not problems)
        browser.close()
    print(f"CLEAN: {check.passed} browser checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
