"""Render the 3 self-contained 1920x1080 dark-mode cards in slides_cards.html to crisp 1080p PNGs.

Zero third-party dependencies required on Windows/macOS/Linux when Microsoft Edge or Google Chrome
is installed; falls back to Playwright if available.

Usage:
    python docs/video_assets/generate_card_pngs.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent
HTML_PATH = ASSETS_DIR / "slides_cards.html"

CARDS: list[tuple[str, str]] = [
    ("1", "card_1_architecture.png"),
    ("2", "card_2_benchmarks.png"),
    ("3", "card_3_guardrails.png"),
]


def _find_chromium_binaries() -> list[Path]:
    """Locate Google Chrome / Microsoft Edge binaries for headless 1080p capture."""
    candidates = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ]
    found_list: list[Path] = []
    seen: set[str] = set()
    for binary in candidates:
        if binary.exists() and str(binary).lower() not in seen:
            found_list.append(binary)
            seen.add(str(binary).lower())

    for name in ("chrome", "google-chrome", "chromium", "chromium-browser", "msedge"):
        found = shutil.which(name)
        if found and found.lower() not in seen:
            found_list.append(Path(found))
            seen.add(found.lower())
    return found_list


def _render_with_chromium(browser: Path, html_path: Path, out_dir: Path) -> list[Path]:
    outputs: list[Path] = []
    base_uri = html_path.resolve().as_uri()

    with tempfile.TemporaryDirectory(prefix="capstone_cards_", dir=str(out_dir)) as tmp_profile:
        for card_id, filename in CARDS:
            out_path = out_dir / filename
            if out_path.exists():
                out_path.unlink()
            url = f"{base_uri}?card={card_id}"
            cmd = [
                str(browser),
                "--headless=new",
                "--no-sandbox",
                "--disable-gpu",
                "--disable-extensions",
                "--disable-background-networking",
                "--no-first-run",
                "--no-default-browser-check",
                "--hide-scrollbars",
                "--force-device-scale-factor=1",
                "--window-size=1920,1080",
                f"--user-data-dir={tmp_profile}",
                f"--screenshot={out_path}",
                url,
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=45)
            if proc.returncode != 0 or not out_path.exists():
                raise RuntimeError(
                    f"Headless capture failed for card {card_id} via {browser.name} "
                    f"(exit {proc.returncode}): {proc.stderr.strip()}"
                )
            outputs.append(out_path)
    return outputs


def _render_with_playwright(html_path: Path, out_dir: Path) -> list[Path]:
    from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

    outputs: list[Path] = []
    base_uri = html_path.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        for card_id, filename in CARDS:
            out_path = out_dir / filename
            page.goto(f"{base_uri}?card={card_id}", wait_until="networkidle")
            page.screenshot(path=str(out_path), full_page=False)
            outputs.append(out_path)
        browser.close()
    return outputs


def main() -> int:
    if not HTML_PATH.exists():
        print(f"ERROR: Could not find {HTML_PATH}", file=sys.stderr)
        return 1

    outputs: list[Path] = []
    errors: list[str] = []

    for browser in _find_chromium_binaries():
        try:
            print(f"Rendering 1920x1080 cards via {browser.name}...")
            outputs = _render_with_chromium(browser, HTML_PATH, ASSETS_DIR)
            break
        except Exception as exc:
            errors.append(f"{browser.name}: {exc}")

    if not outputs:
        try:
            print("Trying Playwright fallback...")
            outputs = _render_with_playwright(HTML_PATH, ASSETS_DIR)
        except Exception as exc:
            errors.append(f"playwright: {exc}")

    if not outputs:
        print(
            "ERROR: Could not render PNGs automatically.\n"
            + "\n".join(f"  - {e}" for e in errors)
            + "\nOpen docs/video_assets/slides_cards.html?card=1 (and ?card=2, ?card=3) "
            "in any browser at 1920x1080 to capture manually.",
            file=sys.stderr,
        )
        return 1

    for path in outputs:
        size_kb = path.stat().st_size / 1024
        print(f"  OK  {path.name} ({size_kb:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
