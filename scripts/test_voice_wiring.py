"""Checkpoint 5 (automated part): voice wiring with a FAKE microphone.

Real speech recognition can't run under automation, so this swaps in a fake
SpeechRecognition that "hears" scripted sentences, and a spy that records what
the page reads aloud. Everything in between (hands-free loop, /say, tools,
Change Orders) is the real thing. Your own voice test is still needed.

Needs: server running on 8001, `pip install playwright`, Microsoft Edge.
Run:   .venv\\Scripts\\python scripts\\test_voice_wiring.py
"""
import sys

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8001"
SENTENCES = ["How's the app going?",
             "Can you add live GPS tracking for the drivers?",
             "No wait, I meant push notifications."]

FAKE_SPEECH = """
window.__heard = %s;
window.__spoken = [];
class FakeRecognition {
  start() {
    const text = window.__heard.shift();
    setTimeout(() => {
      if (text && this.onresult) {
        const alt = [{ transcript: text }]; alt.isFinal = true;
        this.onresult({ resultIndex: 0, results: [alt] });
      }
      this.onend && this.onend();
    }, 400);
  }
  stop() {}
  abort() { this.onend && this.onend(); }
}
window.SpeechRecognition = window.webkitSpeechRecognition = FakeRecognition;
speechSynthesis.speak = u => { window.__spoken.push(u.text); setTimeout(() => u.onend && u.onend(), 30); };
""" % SENTENCES

FAILS = []


def check(label, ok):
    print(f"   {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        FAILS.append(label)


link = httpx.get(f"{BASE}/api/demo").json()[0]["projects"][0]["client_link"]
if httpx.get(f"{BASE}/api/client/{link.split('/')[-1]}").json()["requests"]:
    sys.exit("FreshBake already has requests on file (e.g. from test_e2e.py), so the demo sentences would\n"
             "correctly come back as 'already requested'. Stop the server, run `python -m app.seed --reset`,\n"
             "restart it, then run this test first.")
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(FAKE_SPEECH)
    page.goto(BASE + link, wait_until="domcontentloaded")
    page.wait_for_timeout(800)
    check("mic disabled before the call starts", page.is_disabled("#mic"))

    page.click("#start")   # hands-free is on by default: greeting -> listen -> ... automatically
    # done when every sentence got an answer (greeting + 3 replies) and the mic is idle
    page.wait_for_function("document.querySelectorAll('.line.agent').length >= 4 && "
                           "document.querySelector('#mic').getAttribute('aria-pressed') === 'false'",
                           timeout=90000)
    page.wait_for_timeout(1500)  # let the last reply be spoken
    lines = page.eval_on_selector_all(".line", "els => els.map(e => e.className.split(' ')[1] + ': ' + e.textContent)")
    spoken = page.evaluate("window.__spoken")
    print("\n Transcript on screen:")
    for l in lines:
        print("   " + l)
    print("\n Spoken aloud (sentence by sentence):")
    for s in spoken:
        print("   > " + s)

    check("all three spoken sentences reached the assistant",
          sum(l.startswith("client:") for l in lines) == 3)
    check("greeting was read aloud", any("project assistant" in s for s in spoken))
    check("status reply read aloud", any("percent" in s for s in spoken))
    tags = page.eval_on_selector_all("#logged-tags .tag", "els => els.map(e => e.firstChild.textContent)")
    print(f"\n Logged tags: {tags}")
    check("GPS cancelled, push notifications logged",
          any("push" in t.lower() for t in tags) and not any("gps" in t.lower() for t in tags))
    check("mic idle after silence (no endless listening loop)",
          page.get_attribute("#mic", "aria-pressed") == "false")

    page.click("#end")
    page.wait_for_selector(".request-list .tag.review", timeout=60000)
    check("after End, the request shows as 'Under review'", True)
    check("no JavaScript errors", not errors)
    if errors:
        print("   ", errors)
    browser.close()

print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED: {FAILS}'}")
sys.exit(1 if FAILS else 0)
