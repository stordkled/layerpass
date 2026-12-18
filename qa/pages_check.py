"""Local browser checks for the static visitor demo and the evidence player.

No merchant server, wallet, payment, or Fiber network is involved. HTTP stays
under a loopback subpath; an extra offline run uses the local index file.
"""
import argparse
import hashlib
import io
import re
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import sync_playwright
import zxingcpp

DOCS = Path(__file__).resolve().parents[1] / "docs"
UI = {"index.html", "style.css", "app.js", "practice-qr.js", "printer.svg"}
FILM = {"watch.html", "LayerPass.mp4", "LayerPass.en.vtt", "LayerPass.ja.vtt"}
KINDS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
         ".vtt": "text/vtt; charset=utf-8", ".mp4": "video/mp4"}
MOVIE_SHA = "8e4810ad1553407a445bdc17d9113252610bcac94120b193bc724e02177dcb49"
SECONDS = 90
CUE_COUNT = 18
checks = []


def mark(ok, note):
    if not ok:
        raise AssertionError(note)
    checks.append(note)


class Static(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        name = self.path.removeprefix("/layerpass/") or "index.html"
        if not self.path.startswith("/layerpass/") or name not in UI | FILM:
            return self.send_error(404)
        path = DOCS / name
        body = path.read_bytes()
        total = len(body)
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if match and path.suffix == ".mp4":
            first = int(match[1])
            last = min(total - 1, int(match[2]) if match[2] else total - 1)
            if first > last:
                return self.send_error(416)
            body = body[first:last+1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {first}-{last}/{total}")
        else:
            self.send_response(200)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Type", KINDS[path.suffix])
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the player may stop an unneeded byte-range response


@contextmanager
def site():
    with ThreadingHTTPServer(("127.0.0.1", 0), Static) as server:
        worker = threading.Thread(target=server.serve_forever,
                                  kwargs={"poll_interval": .05}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/layerpass/"
        finally:
            server.shutdown()
            worker.join(2)


def track(lang):
    data = (DOCS / f"LayerPass.{lang}.vtt").read_text(encoding="utf-8-sig")
    def value(stamp):
        h, m, s = stamp.split(":")
        return int(h)*3600 + int(m)*60 + float(s)
    return [[value(a), value(b)] for a,b in re.findall(
        r"(\d\d:\d\d:\d\d\.\d{3}) --> (\d\d:\d\d:\d\d\.\d{3})", data)]


def film(page, width):
    page.locator("a[href='./watch.html']").click()
    movie = page.locator("#film")
    movie.wait_for(state="visible")
    mark(page.locator("video").count() == 1, "single player")
    box = movie.bounding_box()
    mark(abs(box["width"]/box["height"] - 16/9) < .01, "player aspect ratio")
    result = movie.evaluate("""async v => {
      const delay = ms => new Promise(done => setTimeout(done,ms));
      for (const t of v.textTracks) t.mode="hidden";
      v.muted=true;
      await v.play();
      for(let i=0;i<120&&v.currentTime===0;i++)await delay(25);
      const played=!v.paused&&v.currentTime>0;
      v.pause();
      for(let i=0;i<120&&[...v.textTracks].some(t=>!t.cues?.length);i++)await delay(25);
      const tracks=[...v.textTracks].map(t=>[t.language,[...(t.cues||[])].map(c=>[c.startTime,c.endTime])]);
      v.currentTime=v.duration-0.55;
      await v.play();
      for(let i=0;i<200&&!v.ended;i++)await delay(25);
      return {played,ended:v.ended,seconds:v.duration,size:[v.videoWidth,v.videoHeight],
              tracks,error:v.error?.message||""};
    }""")
    mark(result["played"] and result["ended"] and not result["error"], "play, seek and reach end")
    mark(result["seconds"] == SECONDS and result["size"] == [1920,1080], "duration and dimensions")
    times = dict(result["tracks"])
    mark(set(times) == {"en","ja"} and times["en"] == times["ja"], "aligned translations")
    for lang in ["en","ja"]:
        mark(times[lang] == track(lang) and len(times[lang]) == CUE_COUNT, lang+" browser cues")
        page.locator(f"#script-{lang} > summary").click()
        mark(page.locator(f"#script-{lang} li:visible").count() == CUE_COUNT, lang+" transcript")
    mark(page.evaluate("Math.max(document.documentElement.scrollWidth,innerWidth)")<=width, "player fits")
    page.locator("a[href='./index.html']").first.click()
    page.locator("#reserve").wait_for(state="visible")
    mark(page.locator("#reserve").is_enabled(), "return to simulator")


def sample(page):
    shot = page.locator("#practiceCode").screenshot()
    decoded = zxingcpp.read_barcode(Image.open(io.BytesIO(shot)))
    return decoded.text if decoded else None


def compare_practice_matrices(browser):
    """Compare the narrow browser encoder to the bundled Python reference."""
    from importlib.util import spec_from_file_location, module_from_spec
    spec=spec_from_file_location("reference",DOCS.parent/"vendor"/"qrcodegen.py")
    ref=module_from_spec(spec)
    spec.loader.exec_module(ref)
    texts=[f"PRACTICE NON-PAYABLE P1 {visitor} {slot//60}:{slot%60:02} LP-{serial:03} 1 CKB"
           for slot in range(610,681,10) for visitor in ("A","B")
           for serial in (1,9,100,999,1024,10**15+1)]
    with browser.new_context(offline=True) as ctx:
        p=ctx.new_page()
        p.goto((DOCS/"index.html").as_uri())
        samples=p.evaluate("""inputs => {
           const canvas=document.createElement('canvas');
           canvas.width=canvas.height=222;
           const ctx=canvas.getContext('2d',{willReadFrequently:true});
           return inputs.map(text=>{
             practiceQR.paint(canvas,text);
             const px=ctx.getImageData(0,0,222,222).data;
             let bits="";
             for(let y=0;y<29;y++)for(let x=0;x<29;x++)
               bits += px[((y*6+27)*222+x*6+27)*4]<128 ? "1" : "0";
             return bits;
           })
        }""", texts)
    if len(samples)!=len(texts):
        raise AssertionError("Missing practice matrices")
    for text,bits in zip(texts,samples):
        qr=ref.QrCode.encode_segments([ref.QrSegment.make_alphanumeric(text)],
                                      ref.QrCode.Ecc.MEDIUM,3,3,0,False)
        expected="".join("1" if qr.get_module(x,y) else "0" for y in range(29) for x in range(29))
        if bits!=expected:
            raise AssertionError(f"Practice matrix mismatch for {text}")
    print(f"PASS {len(texts)} QR matrix comparisons (separate from browser assertions)")


def exercise(browser, base, width, include_film):
    start = len(checks)
    ctx = browser.new_context(viewport={"width":width,"height":880},
                              has_touch=width<500, is_mobile=width<500,
                              permissions=["clipboard-read","clipboard-write"])
    page = ctx.new_page()
    page.set_default_timeout(6500)
    errors, seen = [], []
    allowed = {base + filename for filename in UI | FILM} | {base}
    def restrict(route):
        req = route.request
        seen.append(req.url)
        if req.method != "GET" or req.url not in allowed:
            errors.append((req.method, urlsplit(req.url).path))
            route.abort()
        else:
            route.continue_()
    ctx.route("**/*", restrict)
    page.on("pageerror", lambda ex: errors.append(str(ex)))
    page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
    page.clock.install()
    q = page.locator
    def click(css):
        q(css).click()
        if not fits():
            raise AssertionError(f"layout wider than {width}px after {css}")
    text = lambda css: q(css).text_content()
    shown = lambda css: q(css).is_visible()
    fits = lambda: page.evaluate("Math.max(document.documentElement.scrollWidth,innerWidth)")<=width
    def clean():
        return (not shown("#mockInvoice") and q("#copyPractice").is_disabled()
                and not q("#invoiceText").input_value()
                and q("#practiceCode").evaluate(
                    "c=>!c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(x=>x)"))
    slot = '.slot[data-slot="630"]'
    def hold():
        click(slot)
        click("#reserve")
    try:
        page.goto(base)
        mark(fits() and q(".slot.free").count()==8 and clean(), "initial schedule")
        mark(q(".cases button").count()==3 and "10 min" in text("#printerCase"), "three use cases")
        mark("Simulator" in text("#mode") and "sample" in text("#price"), "practice labels")
        hold()
        expected = "PRACTICE NON-PAYABLE P1 A 10:30 LP-001 1 CKB"
        mark("Non-payable" in text("#invoiceLabel") and text("#receiverState")=="Open", "open")
        mark(fits() and q("#invoiceText").input_value()==expected, "synthetic value")
        mark(sample(page)==expected, "decode rendered QR")
        mark(q("#invoiceText").evaluate("e=>e.scrollHeight<=e.clientHeight+1"), "readable raw text")
        click("#copyPractice")
        page.get_by_text("Practice text copied.", exact=True).wait_for(state="visible")
        mark(page.evaluate("navigator.clipboard.readText()")==expected, "real clipboard equality")
        click("#language")
        mark(page.locator("html").get_attribute("lang")=="ja" and fits() and
             "支払い不可" in text("#invoiceLabel") and sample(page)==expected, "Japanese QR")
        click("#toolsCase")
        mark(fits() and "防音" in text("#toolsPanel") and clean(), "Japanese concept")
        click("#language")
        mark(q("#toolsPanel article").count()==3 and q("#toolsPanel .unitTag").all_text_contents()
             ==["15 min","20 min","30 min"], "proposed times")
        mark("No bookings" in text("#toolsPanel") and q("main section button:visible").count()==1
             and not shown("#pay"), "preview is non-bookable")
        click("#futureCase")
        mark(fits() and "NOT IMPLEMENTED" in text("#futurePanel") and
             "GPU burst" in text("#futurePanel") and "kiosk" in text("#futurePanel"), "roadmap")
        mark(q("main section button:visible").count()==1 and clean(), "no hidden invoice")
        click("#futureBack")
        mark(sample(page)==expected and text("#receiverState")=="Open", "resume same hold")
        click("#visitorB")
        mark(q(slot).is_disabled() and "Taken" in text(slot) and clean(), "same time locked")
        mark(not shown("#recentSection") and not text("#code"), "second visitor isolation")
        click("#visitorA")
        click("#lab > summary")
        click("#receive")
        mark(text("#receiverState")=="Received" and not shown("#ticket") and clean(), "pending only")
        click("#pay")
        code=text("#code")
        mark(code.startswith("DEMO-A") and shown("#ticket") and clean(), "sample pass on paid")
        click("#check")
        mark(text("#code")==code and "No new pass" in text("#notice"), "same pass")
        click("#visitorB")
        mark(q(slot).is_disabled() and not text("#code") and clean(), "paid pass isolated")
        click("#visitorA")
        click("#admit")
        mark(not text("#code") and not shown("#admit") and text("#stateLine")=="Pass used", "spent")
        click("#retryUsed")
        mark("Reuse denied" in text("#notice") and not text("#code"), "reuse rejected")
        click("#reset")
        hold()
        click("#lab > summary")
        click("#outage")
        mark(text("#receiverState")=="Unknown" and not shown("#ticket") and clean(), "outage")
        click("#visitorB")
        mark(q(slot).is_disabled(), "unresolved still locked")
        click("#visitorA")
        click("#lab > summary")
        click("#expire")
        mark(text("#receiverState")=="Expired" and not shown("#ticket") and clean(), "issuer expiry")
        click("#visitorB")
        hold()
        mark("P1 B 10:30 LP-003" in sample(page), "new reference for B")
        page.clock.fast_forward(181000)
        mark(text("#receiverState")=="Unknown" and not shown("#pay") and clean(), "local timeout")
        click("#visitorA")
        mark(q(slot).is_disabled(), "timer does not release")
        click("#reset")
        mark(clean() and q(".slot.free").count()==8, "reset releases practice records")
        page.reload()
        hold()
        page.evaluate("Object.defineProperty(navigator,'clipboard',{value:undefined,configurable:true})")
        click("#copyPractice")
        mark("manually" in text("#copyResult") and q("#invoiceText").evaluate(
            "e=>e.selectionStart===0&&e.selectionEnd===e.value.length"), "manual copy fallback")
        page.reload()
        mark(clean() and q(".slot.free").count()==8 and fits(), "fresh reload")
        mark(set(seen) <= {base + k for k in UI} | {base}, "no service or film prefetch")
        if include_film:
            # Local simulator time was advanced above. Playback needs real timers.
            player = ctx.new_page()
            player.on("pageerror", lambda ex: errors.append(str(ex)))
            player.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
            player.goto(base)
            film(player, width)
            player.close()
        mark(not errors, f"only successful local static GETs: {errors}")
    finally:
        ctx.close()
    with browser.new_context(offline=True,viewport={"width":width,"height":880}) as offline:
        tab = offline.new_page()
        traffic = []
        tab.on("request", lambda r: traffic.append(r.url) if not r.url.startswith("file:") else None)
        tab.goto((DOCS/"index.html").as_uri())
        tab.locator(slot).click()
        tab.locator("#reserve").click()
        mark(sample(tab)==expected and not traffic, "local file, offline QR")
    print(f"PASS {width}px: {len(checks)-start} browser assertions")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium",type=Path)
    parser.add_argument("--ui-only", action="store_true", help="skip film and caption verification")
    args = parser.parse_args()
    if not args.ui_only:
        mark({x.name for x in DOCS.iterdir()}==UI | FILM, "only documented static files")
        body = (DOCS/"LayerPass.mp4").read_bytes()
        mark(hashlib.sha256(body).hexdigest()==MOVIE_SHA and body.index(b"moov")<body.index(b"mdat"),
             "reviewed fast-start movie")
        spans=track("en")
        mark(spans and spans[0][0]==0 and spans[-1][1]==SECONDS
             and all(a < b for a,b in spans)
             and all(a[1]==b[0] for a,b in zip(spans,spans[1:])), "continuous coverage")
    with site() as base, sync_playwright() as pw:
        opts = {"headless":True}
        if args.chromium:
            opts["executable_path"]=str(args.chromium.resolve(strict=True))
        browser=pw.chromium.launch(**opts)
        try:
            print("Chromium", browser.version)
            compare_practice_matrices(browser)
            for width in (1280,390,320):
                exercise(browser,base,width,not args.ui_only)
        finally:
            browser.close()
    print(f"{len(checks)} static assertions passed" + (" (without video)" if args.ui_only else ""))
