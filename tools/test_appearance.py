"""Run with Python, Playwright and Chromium; pass --chromium to use a local executable."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright


def check_appearance(browser, directory):
    context = browser.new_context(offline=True, device_scale_factor=1.25)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda dialog: dialog.accept())
    url = (Path(__file__).resolve().parents[1] / "blt.html").as_uri()
    page.goto(url + "#web")
    page.evaluate("localStorage.setItem('blt_skin', 'mono')")
    page.reload()

    def radio(name):
        return page.get_by_role("radio", name=name, exact=True)

    assert radio("Chalk").is_checked()
    for width, height in [(1280, 800), (1440, 900), (1920, 1080)]:
        page.set_viewport_size({"width": width, "height": height})
        bounds = [label.bounding_box() for label in page.locator("#skinPicker label").all()]
        assert len(bounds) == 3 and len({box["y"] for box in bounds}) == 1
        assert bounds[-1]["x"] + bounds[-1]["width"] <= width
    radio("Chalk").focus()
    page.keyboard.press("ArrowLeft")
    assert radio("Tech").is_checked()
    page.keyboard.press("ArrowRight")
    assert radio("Chalk").is_checked()

    page.locator("#btnStartNew").click()
    page.locator("#btnDemoMulti").click()
    page.locator("#btnDetect").click()
    page.wait_for_function("segs.length >= 4")
    page.locator("#tierPreset").select_option("standard")
    text = page.locator('#tb tr[data-i="3"] [data-k="text"]')
    text.fill("検索")
    text.press("Tab")
    page.locator("#langToggle").click()
    assert page.locator('.ctxrec[data-i="3"]').inner_text() == "検索"
    assert page.locator('#tb tr.glossrow[data-i="3"] .ilg-m').first.inner_text() == "検索"
    page.evaluate("window.originalRecord = document.querySelector('.ctxrec')")
    snapshot = page.evaluate("workSnapshot()")
    for name in ["Rock", "Tech", "Chalk"]:
        radio(name).check()
        assert page.evaluate("originalRecord === document.querySelector('.ctxrec')")
        assert page.evaluate("workSnapshot()") == snapshot

    for width, height in [(1366, 900), (1920, 1080)]:
        page.set_viewport_size({"width": width, "height": height})
        assert page.locator("#waveCol").evaluate("el => getComputedStyle(el).position") == "sticky"
        assert page.locator("#annoSide").evaluate("el => getComputedStyle(el).position") == "sticky"
        text.click()
        assert text.evaluate("el => document.activeElement === el")
    with page.expect_download() as saved:
        page.locator("#hdrProj").click()
    project = json.loads(saved.value.path().read_text(encoding="utf-8"))
    assert project["segs"][3]["text"] == "検索"

    # EAF imports can keep the entire utterance as a single, explicit morpheme sequence.
    project["segs"][0]["morphs"] = [f"morpheme{i}" for i in range(80)]
    fixture = Path(directory) / "long-session.json"
    fixture.write_text(json.dumps(project), encoding="utf-8")
    page.locator("#projInput").set_input_files(fixture)
    page.wait_for_function("segs[0].morphs?.length === 80")
    group = page.locator('#tb tr.glossrow[data-i="0"] .ilg')
    for name in ["Rock", "Tech", "Chalk"]:
        radio(name).check()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        label = group.locator(".ilg-lbl").bounding_box()
        first = group.locator(".ilg-m").first.bounding_box()
        assert first["x"] >= label["x"] + label["width"]
        assert abs(first["y"] - label["y"]) <= 1

    page.locator("#entryLink").click()
    page.locator("#openStandalone").click()
    with page.expect_download() as downloaded:
        page.locator("#downloadStandalone").click()
    offline_file = Path(directory) / "BLT.html"
    downloaded.value.save_as(offline_file)
    fresh = browser.new_context(offline=True)
    offline = fresh.new_page()
    offline.goto(offline_file.as_uri())
    assert offline.get_by_role("radio", name="Chalk", exact=True).is_checked()
    assert offline.evaluate("segs.length === 0")
    fresh.close()
    context.close()
    assert not errors, errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    with sync_playwright() as playwright, TemporaryDirectory() as directory:
        browser = playwright.chromium.launch(executable_path=args.chromium)
        check_appearance(browser, directory)
        browser.close()
    print("Appearance checks passed.")
