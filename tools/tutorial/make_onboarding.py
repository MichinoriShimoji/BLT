"""Capture the BLT entry, offline download, annotation, dictionary and search screens."""
import argparse
import base64
import html
import json
import re
import subprocess
import tempfile
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[2] / "blt.html"
SECONDS = 5


def make_sources(folder):
    for index, (stem, gloss) in enumerate([("mi", "見る"), ("oki", "起きる")], 1):
        name = f"会話{index:02}"
        with wave.open(str(folder / f"{name}.wav"), "wb") as recording:
            recording.setparams((1, 2, 16000, 0, "NONE", ""))
            recording.writeframes(bytes(32000))
        project = {
            "sessionId": name, "wavName": f"{name}.wav",
            "tiersDef": [{"name": key, "parent": "morph"} for key in ("gloss", "pos")],
            "segs": [{"id": "001", "t0": 0, "t1": 1, "text": stem + "-ta", "note": ["見た。", "起きた。"][index-1],
                      "morphs": [stem, "ta"], "tv": {"gloss": [gloss, "PST"], "pos": ["V", "VAFX"]}}],
        }
        (folder / f"{name}.json").write_text(json.dumps(project, ensure_ascii=False), encoding="utf-8")


def capture(tmp, chrome):
    folder = tmp / "日本語デモ"
    folder.mkdir()
    make_sources(folder)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome)
        page = browser.new_page(viewport={"width": 1120, "height": 680}, locale="ja-JP")
        page.set_default_timeout(7000)
        canvas = browser.new_page(viewport={"width": 1280, "height": 720})
        loc = page.locator
        captions = []

        def scene(target, chapter, caption, english, highlight=None):
            if highlight:
                loc(highlight).evaluate("e=>e.style.outline='3px solid #b66b08'")
            shot = loc(target).screenshot(animations="disabled")
            if highlight:
                loc(highlight).evaluate("e=>e.style.removeProperty('outline')")
            img = base64.b64encode(shot).decode()
            canvas.set_content(f"""<html lang="ja"><meta charset="UTF-8"><style>
            *{{box-sizing:border-box}}body{{margin:0;color:#172f37;background:#ecf2f1;font:20px system-ui,sans-serif}}
            header{{height:58px;display:flex;gap:20px;align-items:center;padding:0 42px;font-weight:650}}
            header b{{color:#226a56}}main{{height:538px;padding:12px 32px;display:grid;place-items:center}}
            img{{max-width:100%;max-height:514px;width:100%;height:100%;object-fit:contain}}
            footer{{height:124px;padding:26px 44px;background:#17383a;color:white;font-size:28px;font-weight:600;line-height:1.45}}
            </style><header><b>BLT</b> {html.escape(chapter)}</header>
            <main><img src="data:image/png;base64,{img}"></main><footer>{html.escape(caption)}</footer></html>""")
            canvas.locator("img").evaluate("img=>img.decode()")
            canvas.screenshot(path=tmp / f"frame{len(captions):02}.png")
            captions.append(english)

        page.goto(APP.as_uri())
        scene("#entryChoose", "バージョンを選ぶ", "最新版は「ウェブで使う」から。これまでの画面を使う場合は「従来版を開く」を選びます。",
              "Choose the latest version to start here, or open the previous edition for the familiar interface.", "#openWeb")
        loc("#openWeb").click()
        scene("#cardFile", "ウェブ版の入口", "作業は3種類。1つの録音を文字起こしするなら「注釈作業」です。",
              "Choose Annotation to transcribe a recording, Dictionary to build a lexicon, or Corpus search to find examples.", "#btnStartNew")
        loc("#btnStartNew").click()
        scene("#cardFile", "注釈作業", "新規の注釈はWAVから。続きの作業は「注釈を再開する」でWAVと保存ファイルを開きます。",
              "Start a new annotation with a WAV. To resume, open the WAV and its saved annotations.", "#btnPickWav")
        loc("#entryLink").click()
        loc("#openStandalone").click()
        scene("#entryDownload", "スタンドアロン版を入手する", "オフラインで使うには、案内画面からスタンドアロンHTMLをダウンロードします。",
              "For offline use, download the standalone HTML from the illustrated guide.", "#downloadStandalone")
        with page.expect_download() as download:
            loc("#downloadStandalone").click()
        downloads = tmp / "Downloads"
        downloads.mkdir()
        local_html = downloads / download.value.suggested_filename
        download.value.save_as(local_html)
        scene(".guide-steps", "ダウンロード後の使い方", "HTMLはダウンロード先からそのまま開けます。資料のフォルダはBLTの中で選びます。",
              "Double-click the HTML in Downloads. Choose your project folder inside BLT.")
        page.goto(local_html.as_uri())
        loc("#dictStart").click()
        scene("#folderTask", "スタンドアロン版で辞書を作る", "「新しく辞書を作る」から言語フォルダを選びます。JSONの個別指定もできます。",
              "Choose Create a dictionary, then choose the language folder or individual JSON files.", "#pickLanguageFolder")
        loc("#languageFolderInput").set_input_files(folder)
        page.wait_for_function("languageFolder?.recordings===2 && !dictionaryBusy")
        scene("#folderTask", "取り込む資料を確認する", "この例では2件のプロジェクトと2件のWAVを確認し、辞書作成に進みます。",
              "Check the two matching projects and recordings, then build the dictionary.", "#beginFolderTask")
        loc("#beginFolderTask").click()
        loc('.anrow[data-h="ta"]').click()
        scene("#anCols", "辞書・用例", "形態素を選ぶと、見出しの下に各資料の用例が並びます。▶でその区間を聞けます。",
              "Select a morpheme to see its entry and examples from both recordings. Press Play to hear an example.")
        with page.expect_download() as saved:
            loc("#dictSave").click()
        assert saved.value.suggested_filename.endswith(".bltdict")
        saved_file = tmp / saved.value.suggested_filename
        saved.value.save_as(saved_file)
        loc("#dictClose").click()
        loc("[data-tab=anno]").click()
        scene(".start-dictionary", "辞書の保存と再開", "「編集用に保存」で .bltdict を保存。次回は「辞書の編集を再開する」から開きます。",
              "Save the editable .bltdict. Use Resume dictionary editing to open it again.", "#dictResume")
        with page.expect_file_chooser() as resume:
            loc("#dictResume").click()
        resume.value.set_files(saved_file)
        loc("#dictControls").wait_for()
        loc("[data-tab=anno]").click()
        loc("#btnStartCorpus").click()
        scene("#folderTask", "横断検索作業", "「横断検索を始める」では、検索対象のフォルダを確認してから進みます。",
              "For corpus search, confirm the folder to search. You can change it here.", "#beginFolderTask")
        loc("#beginFolderTask").click()
        loc(".s-layer").select_option("gloss")
        loc(".s-val").fill("PST")
        loc("#srchRun").click()
        assert loc("#srchResults .kwic-tbl tr").count() == 2
        scene("#tabSearch", "複数の資料を横断検索する", "gloss層で「PST」を検索。2つのプロジェクトの用例が、出典付きで表示されました。",
              "Search the gloss tier for PST. The two matches show which project each example comes from.")
        loc(".kwic-toggle").first.click()
        scene("#srchResults", "例文の詳細注釈", "例文をクリックすると、本文・形態素・グロス・品詞・訳が開きます。色の付いた列が該当箇所です。",
              "Click an example to read the interlinear annotation and translation. The matching morpheme is highlighted down the column.")
        browser.close()
    return captions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chrome", help="Path to Chrome or Chromium")
    parser.add_argument("--embed", action="store_true", help="Update the video and English captions in blt.html")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        captions = capture(tmp, args.chrome)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", f"1/{SECONDS}",
                        "-i", str(tmp / "frame%02d.png"), "-vf", "fps=24", "-c:v", "libx264",
                        "-threads", "3", "-crf", "21", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        str(args.output)], check=True)
    if args.embed:
        def timestamp(i):
            seconds = i * SECONDS
            return f"00:{seconds // 60:02}:{seconds % 60:02}.000"

        vtt = "WEBVTT\n\n" + "\n\n".join(
            f"{timestamp(i)} --> {timestamp(i+1)}\n{caption}" for i, caption in enumerate(captions))
        data = base64.b64encode(args.output.read_bytes()).decode()
        text = APP.read_text(encoding="utf-8")
        text, count = re.subn(r'(?<=id="onboardingMP4">)[^<]*', data, text)
        assert count == 1
        track = base64.b64encode(vtt.encode()).decode()
        text, count = re.subn(r'(?<=data:text/vtt;base64,)[A-Za-z0-9+/=]*', track, text)
        assert count == 1
        APP.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
