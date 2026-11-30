"""Run with python tools/test_search_details.py (requires Playwright and Chromium)."""
import argparse
import io
import json
import struct
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright


def project(name, text, **settings):
    tiers = [{"name": tier, "parent": parent} for tier, parent in
             [("gloss", "morph"), ("pos", "morph"), ("IPA", "seg")]]
    segments = [
        {"id": "example-1", "spk": "A", "t0": 0, "t1": 1, "text": "first"},
        {"id": "example-2", "spk": "B", "t0": 1, "t1": 2, "text": text,
         "note": name + " translation",
         "tv": {"gloss": ["ROOT", "PST", "PST"], "pos": ["V", "AFX", "AFX"],
                "IPA": name + " transcription"}},
    ]
    payload = {"sessionId": name, "mainTextName": "text0", "speakers": ["A", "B"],
               "tiersDef": tiers, "segs": segments, **settings}
    return {"name": name + ".json", "mimeType": "application/json",
            "buffer": json.dumps(payload).encode()}


def search(page, unit="record", layer="text", query=""):
    page.locator("#srchUnit").select_option(unit)
    page.locator("#srchConds .s-layer").select_option(layer)
    page.locator("#srchConds .s-val").fill(query)
    page.locator("#srchRun").click()
    return page.locator(".kwic-row")


def recording(name, sample):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        for level in [sample, sample + 1]:
            wav.writeframes(struct.pack("<hh", level, -level) * 4000)
    return {"name": name, "mimeType": "audio/wav", "buffer": buffer.getvalue()}


def play(row):
    page = row.page
    previous = page.evaluate("corpusPlayer?.src")
    row.locator(".kplay").click()
    page.wait_for_function("prev => corpusPlayer?.src !== prev && corpusPlayer?.currentTime > 0", arg=previous)
    expect(page.locator("#tabSearch")).to_be_visible()


def check_recording(row, sample):
    play(row)
    assert row.page.evaluate("corpusPlayer.duration") == 1
    assert row.page.evaluate("""async () => {
        const bytes = await (await fetch(corpusPlayer.src)).arrayBuffer();
        return new DataView(bytes).getInt16(44, true);
    }""") == sample


def check_details(row, name, text):
    toggle = row.locator(".kwic-toggle")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    detail = row.page.locator("#" + toggle.get_attribute("aria-controls"))
    expect(detail).to_be_visible()
    assert row.evaluate("(r, id) => r.nextElementSibling.id === id", detail.get_attribute("id"))
    expect(detail.locator(".kwic-source dt")).to_have_text("text0")
    expect(detail.locator(".kwic-source dd")).to_have_text(text)
    expect(detail.locator(".kwic-translation dd")).to_have_text(name + " translation")
    expect(detail.locator(".kwic-aux dd")).to_have_text(name + " transcription")
    expect(detail.locator(".igt-gloss td")).to_have_text(["ROOT", "PST", "PST"])
    expect(detail.locator("tr").filter(has=row.page.get_by_role("rowheader", name="pos")).locator("td")).to_have_text(["V", "AFX", "AFX"])
    return detail


def single_project(page):
    page.locator("#btnStartNew").click()
    page.locator("#btnDemoMulti").click()
    page.locator("#btnDetect").click()
    page.locator(".tab[data-tab=search]").click()
    rows = search(page)
    assert rows.count() > 0
    expect(page.locator(".kwic-toggle")).to_have_count(rows.count())
    expect(page.get_by_role("button", name="▶ 再生", exact=True)).to_have_count(rows.count())
    play(rows.first)
    expect(page.locator(".kwic-detail")).to_have_count(0)

    page.locator("#projInput").set_input_files(project("one", "tar-ta-ta"))
    page.wait_for_function("segs[1]?.id === 'example-2'")
    page.locator(".tab[data-tab=search]").click()
    rows = search(page)
    expect(rows).to_have_count(2)
    detail = check_details(rows.nth(1), "one", "tar-ta-ta")
    expect(detail.locator(".igt-form td")).to_have_text(["tar", "-ta", "-ta"])
    rows.nth(1).locator(".kwic-toggle").press("Enter")
    expect(detail).to_have_count(0)
    expect(page.locator("#tabSearch")).to_be_visible()

    rows = search(page, "morph", "gloss", "PST")
    expect(rows).to_have_count(2)
    for i in range(2):
        detail = check_details(rows.nth(i), "one", "tar-ta-ta")
        expect(detail.locator(".igt-gloss td.matched")).to_have_text("PST")
        expect(detail.locator(".igt-gloss td").nth(i + 1)).to_have_class("matched")
    play(rows.last)
    expect(page.locator(".kwic-detail")).to_have_count(2)
    rows.first.locator(".kwic-toggle").click()
    expect(page.locator(".kwic-detail")).to_have_count(1)
    detail.locator(".kwic-edit").click()
    expect(page.locator("#tabAnno")).to_be_visible()
    assert page.evaluate("segs[sel].id") == "example-2"

    page.locator(".tab[data-tab=search]").click()
    search(page, query="first").first.locator(".kwic-k").click()
    expect(page.locator("#tabAnno")).to_be_visible()
    assert page.evaluate("segs[sel].id") == "example-1"


def corpus_search(page):
    page.locator("#btnStartCorpus").click()
    page.locator("#startCorpusInput").set_input_files(
        [project("one", "tar-ta-ta"), project("two", "nir-ri-ri", multiCh=True)])
    expect(page.locator("#folderTask")).not_to_be_visible()
    rows = search(page, "record", "gloss", "PST")
    expect(rows).to_have_count(2)
    expect(page.locator(".kwic-toggle")).to_have_count(2)
    for i, (name, text) in enumerate([("one", "tar-ta-ta"), ("two", "nir-ri-ri")]):
        row = rows.nth(i)
        detail = check_details(row, name, text)
        expect(detail.locator(".kwic-edit")).to_have_count(0)
        row.locator(".kwic-k").click()
        expect(detail).to_have_count(0)
    page.locator("#langToggle").click()
    rows = search(page, "morph", "gloss", "PST")
    expect(rows).to_have_count(4)
    rows.last.get_by_role("button", name="Annotations").press("Space")
    expect(page.locator(".kwic-detail .igt-form td.matched")).to_have_text("-ri")
    expect(page.get_by_role("button", name="Select WAV")).to_have_count(4)
    with page.expect_file_chooser() as chooser:
        rows.last.get_by_role("button", name="Select WAV").click()
    chooser.value.set_files(recording("speaker-B.wav", 1600))
    expect(page.get_by_role("button", name="▶ Play")).to_have_count(2)
    expect(page.locator(".kwic-detail")).to_be_visible()
    check_recording(rows.last, 1601)
    rows = search(page)
    expect(rows.nth(2).get_by_role("button", name="Select WAV")).to_be_visible()
    expect(rows.first.get_by_role("button", name="Select WAV")).to_be_visible()
    with page.expect_file_chooser() as chooser:
        rows.first.get_by_role("button", name="Select WAV").click()
    chooser.value.set_files(recording("one.wav", 2400))
    expect(page.get_by_role("button", name="▶ Play")).to_have_count(3)
    check_recording(rows.first, 2400)
    check_recording(rows.nth(1), 2401)


def single_wav_search(page):
    page.locator("#btnStartNew").click()
    page.locator("#wavInput").set_input_files(recording("one.wav", 800))
    page.wait_for_function("env !== null")
    page.locator("#projInput").set_input_files(project("one", "tar-ta-ta"))
    page.wait_for_function("segs[1]?.id === 'example-2'")
    page.locator(".tab[data-tab=search]").click()
    rows = search(page, "morph", "gloss", "PST")
    expect(page.locator(".kplay")).to_have_count(2)
    check_recording(rows.last, 801)


def folder_search(page):
    with TemporaryDirectory() as folder:
        for payload in [project("one", "tar-ta-ta"), recording("one.wav", 3200)]:
            (Path(folder) / payload["name"]).write_bytes(payload["buffer"])
        page.locator("#btnStartCorpus").click()
        page.locator("#languageFolderInput").set_input_files(folder)
        page.locator("#beginFolderTask").click()
        rows = search(page)
        expect(page.locator(".kplay")).to_have_count(2)
        check_recording(rows.nth(1), 3201)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html", type=Path, default=Path(__file__).resolve().parents[1] / "blt.html")
    parser.add_argument("--chromium")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium)
        for check in [single_project, single_wav_search, corpus_search, folder_search]:
            page = browser.new_page(offline=True, viewport={"width": 1440, "height": 920})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(args.html.resolve().as_uri() + "#web")
            check(page)
            assert not errors, errors
            page.close()
        browser.close()
    print("Passed: search details, segment playback, folder WAVs and per-speaker attachment")


if __name__ == "__main__":
    main()
