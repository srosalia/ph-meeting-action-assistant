"""Real headless-Chromium Selenium browser E2E test (Next.js production build + real local Whisper worker).

Reports two clearly separated assertion groups:
  1. REAL UPLOAD-TO-SEEK (no mocks): Uploads Clip 1 through the browser UI with offset 1440s,
     waits for the real background faster-whisper worker to reach `ready`, reads the live extracted
     decision's actual clip start (`data-clip-start`), verifies it falls within the documented
     five-minute ruling passage window ([166.54, 186.54]), independently checks the displayed
     original time using `offset + live_clip_start`, clicks the evidence button, and verifies
     `<audio>.currentTime` jumped within +/- 1.0s of `live_clip_start`.
  2. FIXTURE-BACKED REVIEW PERSISTENCE (explicitly labeled synthetic fixture): Seeds the labeled
     fixture meeting via scripts/seed_demo_fixture.py, opens it in the browser UI, clicks Confirm
     on item 1 and Dismiss on item 2, refreshes the browser (`driver.refresh()`), reopens the
     fixture meeting, and verifies both uppercase rendered badges (`CONFIRMED`, `DISMISSED`) and
     stable `data-review-status` attributes (`confirmed`, `dismissed`) survived the refresh.
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.seed_demo_fixture import FIXTURE_TITLE, seed_labeled_action_fixture

WEB_DIR = ROOT / "web"
NEXT_BIN = WEB_DIR / "node_modules" / ".bin" / "next"
CLIP1_PATH = ROOT / "audio" / "clip1_senate_20260707_002400_002730.mp3"
PORT = 3022
BASE_URL = f"http://127.0.0.1:{PORT}"
OFFSET_SEC = 1440.0
SEEK_TOLERANCE_SEC = 1.0
KNOWN_RULING_START_SEC = 176.54
LIVE_BOUNDARY_TOLERANCE_SEC = 10.0


def format_ui_hms(total_sec: float) -> str:
    """Match web/src/app/page.tsx formatHms (HH:MM:SS.d) for independent original-time verification."""
    s = max(0.0, float(total_sec))
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    sec = f"{s % 60:04.1f}"
    return f"{h:02d}:{m:02d}:{sec}"


def build_headless_driver() -> webdriver.Chrome:
    opts = Options()
    opts.binary_location = shutil.which("chromium") or "/usr/bin/chromium"
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--autoplay-policy=no-user-gesture-required")
    opts.add_argument("--window-size=1400,1000")
    driver_path = shutil.which("chromedriver") or "/usr/bin/chromedriver"
    service = Service(executable_path=driver_path)
    return webdriver.Chrome(service=service, options=opts)


class TestBrowserUploadToReviewE2E(unittest.TestCase):
    """Real headless-Chromium browser E2E test: real Clip 1 upload/seek + fixture-backed Confirm/Dismiss persistence."""

    def test_browser_real_clip1_upload_seek_and_fixture_review_persistence(self):
        self.assertTrue(CLIP1_PATH.exists(), f"Missing real audio clip: {CLIP1_PATH}")
        self.assertTrue(NEXT_BIN.exists(), f"Missing Next.js binary: {NEXT_BIN}")

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            env = {
                **os.environ,
                "LOCAL_DATA_DIR": str(data_dir),
                "WHISPER_MODEL": "small",
                "EXTRACTOR_MODE": "local",
                "PORT": str(PORT),
            }
            server = subprocess.Popen(
                [str(NEXT_BIN), "start", "-p", str(PORT), "-H", "127.0.0.1"],
                cwd=str(WEB_DIR),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            driver = None
            try:
                ready = False
                for _ in range(40):
                    try:
                        with urllib.request.urlopen(f"{BASE_URL}/api/meetings", timeout=2) as r:
                            if r.status == 200:
                                ready = True
                                break
                    except Exception:
                        time.sleep(0.3)
                self.assertTrue(ready, "Next.js server failed to start")

                driver = build_headless_driver()
                driver.get(BASE_URL)
                wait = WebDriverWait(driver, 20)

                # =====================================================================
                # PART A: REAL UPLOAD-TO-SEEK (no frozen timestamp assumptions)
                # =====================================================================
                title_input = wait.until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, 'input[placeholder*="Meeting title"]'))
                )
                offset_input = driver.find_element(By.CSS_SELECTOR, 'input[type="number"]')
                file_input = driver.find_element(By.CSS_SELECTOR, 'input[type="file"]')
                submit_btn = driver.find_element(By.CSS_SELECTOR, 'button[type="submit"]')

                title_input.clear()
                title_input.send_keys("Senate Trial Clip 1 (Browser E2E)")
                offset_input.clear()
                offset_input.send_keys(str(int(OFFSET_SEC)))
                file_input.send_keys(str(CLIP1_PATH.resolve()))
                submit_btn.click()

                WebDriverWait(driver, 180, poll_frequency=2.0).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "section .badge.status-ready"))
                )

                decisions_header = driver.find_element(
                    By.XPATH, "//h2[contains(text(), 'Explicit Decisions')]"
                ).text
                actions_header = driver.find_element(
                    By.XPATH, "//h2[contains(text(), 'Proposed Action Items')]"
                ).text
                self.assertIn("Explicit Decisions (1)", decisions_header)
                self.assertIn("Proposed Action Items (0)", actions_header)

                WebDriverWait(driver, 15).until(
                    lambda d: d.execute_script(
                        "const a = document.querySelector('audio'); return a && a.readyState >= 1 && a.duration > 100;"
                    )
                )

                # Read live evidence start dynamically from the rendered ruling button
                dec_seek_btn = driver.find_element(
                    By.XPATH,
                    "//h2[contains(text(), 'Explicit Decisions')]/following-sibling::div//button[contains(@class, 'evidence-btn')]",
                )
                live_clip_start = float(dec_seek_btn.get_attribute("data-clip-start"))
                self.assertGreaterEqual(live_clip_start, KNOWN_RULING_START_SEC - LIVE_BOUNDARY_TOLERANCE_SEC)
                self.assertLessEqual(live_clip_start, KNOWN_RULING_START_SEC + LIVE_BOUNDARY_TOLERANCE_SEC)

                expected_clip_label = format_ui_hms(live_clip_start)
                expected_orig_label = format_ui_hms(live_clip_start + OFFSET_SEC)
                self.assertIn(expected_clip_label, dec_seek_btn.text)
                self.assertIn(f"Orig {expected_orig_label}", dec_seek_btn.text)

                dec_seek_btn.click()
                time.sleep(0.5)
                audio_state = driver.execute_script(
                    "const a = document.querySelector('audio'); return {currentTime: a.currentTime, duration: a.duration};"
                )
                delta_sec = abs(float(audio_state["currentTime"]) - live_clip_start)
                self.assertLessEqual(
                    delta_sec,
                    SEEK_TOLERANCE_SEC,
                    f"Audio currentTime={audio_state['currentTime']} not within +/-{SEEK_TOLERANCE_SEC}s of live start {live_clip_start}s",
                )

                seek_banner = driver.find_element(By.XPATH, "//div[contains(text(), 'Seeked to clip')]").text
                self.assertIn(expected_clip_label, seek_banner)
                self.assertIn(f"original recording {expected_orig_label}", seek_banner)

                print(
                    f"[BROWSER REAL UPLOAD-TO-SEEK PASS] live_clip_start={live_clip_start:.2f}s | "
                    f"audio.currentTime={audio_state['currentTime']:.2f}s | orig={expected_orig_label}"
                )

                # =====================================================================
                # PART B: FIXTURE-BACKED CONFIRM/DISMISS RELOAD PERSISTENCE
                # =====================================================================
                seed_labeled_action_fixture(data_dir)
                driver.refresh()

                fixture_card = wait.until(
                    EC.element_to_be_clickable(
                        (By.XPATH, f"//aside//div[contains(text(), '{FIXTURE_TITLE}')]")
                    )
                )
                fixture_card.click()

                wait.until(
                    EC.text_to_be_present_in_element(
                        (By.XPATH, "//h2[contains(text(), 'Proposed Action Items')]"),
                        "Proposed Action Items (2)",
                    )
                )

                action_cards = driver.find_elements(
                    By.XPATH,
                    "//h2[contains(text(), 'Proposed Action Items')]/following-sibling::div[contains(@class, 'action-card')]",
                )
                self.assertEqual(len(action_cards), 2)
                action_cards[0].find_element(By.CSS_SELECTOR, "button.confirm").click()
                WebDriverWait(driver, 10).until(
                    lambda d: d.find_elements(
                        By.XPATH,
                        "//h2[contains(text(), 'Proposed Action Items')]/following-sibling::div[contains(@class, 'action-card')]",
                    )[0].get_attribute("data-review-status")
                    == "confirmed"
                )
                action_cards = driver.find_elements(
                    By.XPATH,
                    "//h2[contains(text(), 'Proposed Action Items')]/following-sibling::div[contains(@class, 'action-card')]",
                )
                action_cards[1].find_element(By.CSS_SELECTOR, "button.dismiss").click()
                WebDriverWait(driver, 10).until(
                    lambda d: d.find_elements(
                        By.XPATH,
                        "//h2[contains(text(), 'Proposed Action Items')]/following-sibling::div[contains(@class, 'action-card')]",
                    )[1].get_attribute("data-review-status")
                    == "dismissed"
                )

                # Refresh browser, reopen fixture meeting, and assert both rendered uppercase labels and stable status attributes
                driver.refresh()
                fixture_card_after = wait.until(
                    EC.element_to_be_clickable(
                        (By.XPATH, f"//aside//div[contains(text(), '{FIXTURE_TITLE}')]")
                    )
                )
                fixture_card_after.click()
                wait.until(
                    EC.text_to_be_present_in_element(
                        (By.XPATH, "//h2[contains(text(), 'Proposed Action Items')]"),
                        "Proposed Action Items (2)",
                    )
                )

                reloaded_cards = driver.find_elements(
                    By.XPATH,
                    "//h2[contains(text(), 'Proposed Action Items')]/following-sibling::div[contains(@class, 'action-card')]",
                )
                self.assertEqual(len(reloaded_cards), 2)
                badge_1 = reloaded_cards[0].find_element(By.CSS_SELECTOR, ".badge")
                badge_2 = reloaded_cards[1].find_element(By.CSS_SELECTOR, ".badge")
                self.assertEqual(badge_1.get_attribute("data-review-status"), "confirmed")
                self.assertEqual(badge_2.get_attribute("data-review-status"), "dismissed")
                self.assertEqual(badge_1.text.strip().upper(), "CONFIRMED")
                self.assertEqual(badge_2.text.strip().upper(), "DISMISSED")

                print(
                    f"[BROWSER FIXTURE PERSISTENCE PASS] after driver.refresh(): "
                    f"item1={badge_1.text.strip().upper()} (attr={badge_1.get_attribute('data-review-status')}), "
                    f"item2={badge_2.text.strip().upper()} (attr={badge_2.get_attribute('data-review-status')})"
                )
            finally:
                if driver is not None:
                    try:
                        driver.quit()
                    except Exception:
                        pass
                try:
                    os.killpg(os.getpgid(server.pid), signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(server.pid), signal.SIGKILL)
                    except ProcessLookupError:
                        pass


if __name__ == "__main__":
    unittest.main()
