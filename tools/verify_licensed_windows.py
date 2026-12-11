"""Windows-only, real picker/Thorium interoperability check in a disposable runner.

No picker or reader launch function is replaced. Run only on an empty CI desktop;
the official NSIS payload is extracted into its normal per-user program directory.
No installer agreement, account, user book or system security setting is involved.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import traceback
from urllib.parse import urlsplit
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "https://github.com/edrlab/thorium-reader/releases/download/v3.5.1/Thorium-3.5.1-x64.exe"
RELEASE_SHA = "ad33003c0648b8f8f91cb9368b457701f23b1ed9443b01c94934f756f7ed98fd"
LICENSE = "https://www.edrlab.org/public/feed/the-waste-land/the-waste-land.lcpl"
PICKER_TITLE = "选择交给 Thorium 的本人授权 EPUB"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def await_result(check, seconds=30):
    deadline, last = time.monotonic() + seconds, None
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except ChildProcessError:
            raise
        except Exception as error:
            last = error
        time.sleep(.15)
    raise TimeoutError(f"Condition did not become true: {last}")


def fetch(url, target, limit, expected=None):
    import requests
    assert urlsplit(url).scheme == "https"
    with requests.get(url, stream=True, timeout=(15, 60)) as response:
        response.raise_for_status()
        size = 0
        with target.open("wb") as output:
            for block in response.iter_content(128 << 10):
                size += len(block)
                if size > limit:
                    raise ValueError("Official test asset exceeded its size bound")
                output.write(block)
    if expected:
        assert digest(target) == expected, "Official asset digest mismatch"


def prepare(out):
    installer = out / "Thorium-3.5.1-x64.exe"
    fetch(RELEASE, installer, 160 << 20, RELEASE_SHA)
    seven = shutil.which("7z") or str(Path(os.environ["ProgramFiles"]) / "7-Zip/7z.exe")
    unpack = out / "installer-payload"
    unpack.mkdir()
    subprocess.run([seven, "x", "-y", "-o" + str(unpack), str(installer)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    archives = list(unpack.rglob("app-64.7z"))
    assert len(archives) == 1, "Expected the official x64 NSIS application payload"
    installed = Path(os.environ["LOCALAPPDATA"]) / "Programs/Thorium"
    assert not installed.exists(), "This check requires an empty, disposable Windows desktop"
    installed.mkdir(parents=True)
    subprocess.run([seven, "x", "-y", "-o" + str(installed), str(archives[0])], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    exe = installed / "Thorium.exe"
    assert exe.is_file()

    license_path = out / "publisher.lcpl"
    fetch(LICENSE, license_path, 256 << 10)
    document = json.loads(license_path.read_bytes())
    assert document["encryption"]["profile"] == "http://readium.org/lcp/profile-2.1"
    publication, = [x for x in document["links"] if x["rel"] == "publication"]
    assert urlsplit(publication["href"]).hostname == "front-prod.edrlab.org"
    original = out / "missing-license.epub"
    fetch(publication["href"], original, 32 << 20, publication["hash"])
    full = out / "本人授权书 & sample.epub"
    with ZipFile(original) as source, ZipFile(full, "w") as destination:
        assert "META-INF/license.lcpl" not in source.namelist()
        for info in source.infolist():
            destination.writestr(info, source.read(info))
        destination.writestr("META-INF/license.lcpl", license_path.read_bytes())
    return exe, original, full


def native_control(window, name, role=None):
    choices = [w for w in window.descendants(control_type=role) if w.is_visible()
               and w.window_text() == name] if role else [
                   w for w in window.descendants() if w.is_visible() and w.window_text() == name]
    assert len(choices) == 1, f"Expected one visible native control {name!r}, found {len(choices)}"
    return choices[0]


def invoke(control):
    if hasattr(control, "invoke"):
        control.invoke()
    elif hasattr(control, "click"):
        control.click()
    else:
        control.click_input()


def screenshot(window, path):
    from PIL import ImageStat
    picture = window.capture_as_image()
    assert picture is not None and min(picture.size) > 100
    assert max(ImageStat.Stat(picture.convert("RGB")).stddev) > 3, "Blank native capture"
    picture.save(path)


def stable_body(window, expected=None):
    """Get an independently rendered page region, excluding changing reader chrome."""
    from PIL import ImageChops, ImageStat
    # Thorium briefly outlines navigation targets for up to two seconds.
    # Require sustained visual quiescence rather than two adjacent early frames.
    previous, unchanged_since = None, None
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        image = window.capture_as_image().convert("RGB")
        w, h = image.size
        body = image.crop((int(w * .12), int(h * .22), int(w * .88), int(h * .82)))
        ready = max(ImageStat.Stat(body).stddev) > 3
        if ready and expected is not None:
            ready = body.size == expected.size and max(ImageStat.Stat(
                ImageChops.difference(body, expected)).rms) < 1.5
        pixels = body.tobytes() if ready else None
        now = time.monotonic()
        if pixels is not None and previous == pixels:
            if unchanged_since is not None and now - unchanged_since >= 2.5:
                return body
        else:
            unchanged_since = now if pixels is not None else None
        previous = pixels
        time.sleep(.2)
    raise TimeoutError("Reader body stayed blank, unstable, or different from the saved page")


def choose_native(path=None):
    import psutil
    from pywinauto import Desktop
    def locate():
        children = {p.pid for p in psutil.Process().children(recursive=True)}
        windows = [w for w in Desktop(backend="uia").windows(title=PICKER_TITLE)
                   if w.element_info.process_id in children]
        return windows[0] if len(windows) == 1 else None
    dialog = await_result(locate)
    if path is None:
        invoke(native_control(dialog, "Cancel", "Button"))
        return
    fields = [w for w in dialog.descendants(control_type="Edit") if w.is_visible()
              and ("File name" in w.window_text() or w.element_info.automation_id in ("1148", "1001"))]
    if len(fields) != 1:
        combo = native_control(dialog, "File name:", "ComboBox")
        fields = combo.descendants(control_type="Edit")
    assert len(fields) == 1, "Could not identify the native filename edit field"
    fields[0].set_edit_text(str(path))
    # Explorer exposes other Open buttons (navigation/split-button children).
    # Select the dialog's IDOK button, never an arbitrary same-named control.
    buttons = [w for w in dialog.descendants(control_type="Button")
               if w.is_visible() and w.is_enabled() and w.window_text() == "Open"
               and w.element_info.automation_id == "1"]
    assert len(buttons) == 1, [(w.window_text(), w.element_info.automation_id)
                               for w in dialog.descendants(control_type="Button") if w.is_visible()]
    invoke(buttons[0])


def reader_window(process, title=None):
    import psutil
    from pywinauto import Desktop
    if process.poll() is not None:
        raise ChildProcessError(f"Official Thorium exited before a window appeared: {process.returncode}")
    pids = {process.pid} | {p.pid for p in psutil.Process(process.pid).children(recursive=True)}
    found = [w for w in Desktop(backend="uia").windows()
             if w.element_info.process_id in pids and w.window_text().startswith("Thorium")
             and (title is None or w.window_text() == title)]
    return found[0] if len(found) == 1 else None


def stop_reader(process):
    import psutil
    if process is None or process.poll() is not None:
        return
    parent = psutil.Process(process.pid)
    children = parent.children(recursive=True)
    for child in reversed(children):
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    _, alive = psutil.wait_procs(children, timeout=5)
    for child in alive:
        child.kill()


def location(profile):
    try:
        # Thorium 3.5 writes live positions per publication. The global state
        # deliberately omits win.registry.reader until a later shutdown snapshot.
        files = list(profile.glob("config-data-json/publication/*/locator.json"))
        if not files:
            return None
        path, = files
        saved = json.loads(path.read_text(encoding="utf-8"))
        return saved["locator"]
    except (OSError, KeyError, ValueError):
        return None


def run(out):
    from playwright.sync_api import sync_playwright, expect
    exe, missing, valid = prepare(out)
    # The entire hosted Windows VM is disposable. Use the reader's normal empty
    # profile so the product's unmodified file launch reaches that same instance.
    profile = Path(os.environ["APPDATA"]) / "EDRLab.ThoriumReader"
    assert not profile.exists(), "Refusing to use a preexisting Thorium library"
    for name in ("data", "sources"):
        (out / name).mkdir()
    os.environ.update(WR_DATA_DIR=str(out / "data"), WR_SOURCES_DIR=str(out / "sources"),
                      WR_AUTH_PASSWORD="", WR_DISABLE_BACKGROUND="1", WR_TEST="1")
    sys.path.insert(0, str(ROOT))
    import app
    from werkzeug.serving import make_server
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    process = None
    log = (out / "reader.log").open("w", encoding="utf-8")
    results = {"platform": sys.platform, "reader_version": "3.5.1", "release_sha256": RELEASE_SHA,
               "licensed_book_sha256": digest(valid), "license_altered": False, "steps": []}
    def record(step):
        results["steps"].append(step)
        (out / "progress.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(step, flush=True)
    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 1180, "height": 800})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/library?tab=downloaded")
            expect(page).to_have_title("我的书架 · webnovel_rules")
            page.get_by_text("打开本地授权书", exact=True).click()
            panel = page.locator("#licensed-reading")
            button = panel.get_by_role("button")
            expect(button).to_be_visible()
            for book, expected in [
                    (None, "已取消"),
                    (ROOT / "tests/fixtures/licensed_reading/expired-basic.epub", "已经到期"),
                    (missing, "缺少内嵌许可")]:
                button.click()
                choose_native(book)
                expect(panel.get_by_role("status")).to_contain_text(expected, timeout=20000)
                record(expected)
            process = subprocess.Popen([str(exe)], stdout=log, stderr=log)
            await_result(lambda: reader_window(process))
            button.click()
            choose_native(valid)
            expect(panel.get_by_role("status")).to_contain_text("已请求 Thorium", timeout=20000)
            page.screenshot(path=out / "shelf-handoff.png")
            record("native Unicode filename selected and accepted by shelf")
            library = await_result(lambda: reader_window(process))
            publication = await_result(lambda: native_control(library, "The Waste Land - T.S. Eliot"))
            invoke(publication)
            password = await_result(lambda: native_control(reader_window(process), "Passphrase", "Edit"))
            password.set_edit_text("edrlab rocks")  # Publisher's public interoperability-test passphrase.
            invoke(native_control(reader_window(process), "Open", "Button"))
            reader = await_result(lambda: reader_window(process, "Thorium - The Waste Land"), 60)
            await_result(lambda: any("April is the cruellest month" in c.window_text()
                                    for c in reader.descendants(control_type="Text")), 30)
            screenshot(reader, out / "reader-first.png")
            first = await_result(lambda: location(profile))
            invoke(native_control(reader, "Go forward", "Button"))
            second = await_result(lambda: (p if (p := location(profile))
                                          and p["locations"]["progression"] > first["locations"]["progression"] else None))
            second_pixels = stable_body(reader)
            screenshot(reader, out / "reader-second.png")
            record("production license unlocked; actual page displayed and advanced")
            stop_reader(process)
            process = subprocess.Popen([str(exe)], stdout=log, stderr=log)
            library = await_result(lambda: reader_window(process))
            invoke(await_result(lambda: native_control(library, "The Waste Land - T.S. Eliot")))
            reader = await_result(lambda: reader_window(process, "Thorium - The Waste Land"), 60)
            await_result(lambda: location(profile) == second)
            resumed_pixels = stable_body(reader, second_pixels)
            assert second_pixels.size == resumed_pixels.size
            from PIL import ImageChops, ImageStat
            difference = ImageChops.difference(second_pixels, resumed_pixels)
            assert max(ImageStat.Stat(difference).rms) < 1.5, "Cold resume displayed a different page"
            screenshot(reader, out / "reader-resumed.png")
            record("new process reopened the same local publication at the saved locator")
            assert not errors, errors
            results.update(success=True, first_locator=first, resumed_locator=second)
            (out / "result.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        if not (out / "result.json").exists():
            # Retain only this disposable fixture's reader windows, never other
            # desktop applications. Do not dump Edit values or process environments.
            import psutil
            from pywinauto import Desktop
            owned = set()
            for candidate in psutil.process_iter(["pid", "exe"]):
                if candidate.info["exe"] and Path(candidate.info["exe"]) == exe:
                    owned.add(candidate.pid)
            observed = []
            for index, window in enumerate(Desktop(backend="uia").windows()):
                if window.element_info.process_id not in owned:
                    continue
                try:
                    screenshot(window, out / f"failure-window-{index}.png")
                    observed.append({"title": window.window_text(), "controls": [
                        {"role": c.element_info.control_type,
                         "name": "[edit omitted]" if c.element_info.control_type == "Edit" else c.window_text(),
                         "id": c.element_info.automation_id, "visible": c.is_visible()}
                        for c in window.descendants()][:2000]})
                except Exception as error:
                    observed.append({"capture_error": type(error).__name__})
            (out / "native-failure.json").write_text(json.dumps(observed, ensure_ascii=False, indent=2), encoding="utf-8")
        stop_reader(process)
        for source in profile.glob("app-logs/*.txt"):
            shutil.copyfile(source, out / ("thorium-" + source.name))
        log.close()
        server.shutdown()
        worker.join(timeout=10)
        server.server_close()


def main():
    # Windows hosted runners can inherit a cp1252 console. Native controls and
    # application JSON remain Unicode; the test's own progress output must too.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Requires a disposable Windows GUI runner")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    try:
        run(out)
    except Exception:
        (out / "failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise


if __name__ == "__main__":
    main()
