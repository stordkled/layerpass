"""Optional end-to-end checks. Starts the shipped app in a temporary sandbox on loopback."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from pathlib import Path
import os
import re
import socket
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright, expect

BASE = Path(__file__).resolve().parents[1]
checks = []


def mark(condition, label):
    if not condition:
        raise AssertionError(label)
    checks.append(label)
    print("PASS:",label,flush=True)


def item(page, selector):
    return page.locator(selector)


def visible(page, selector, timeout=6000):
    item(page,selector).wait_for(state="visible",timeout=timeout)


@contextmanager
def launch_app(hold=180):
    with socket.socket() as bind:
        bind.bind(("127.0.0.1",0))
        port=bind.getsockname()[1]
    with tempfile.TemporaryDirectory() as tmp:
        app=subprocess.Popen([sys.executable,"-B",str(BASE/"app.py"),"--mode","sandbox","--port",str(port),
            "--db",str(Path(tmp)/"demo.sqlite"),"--hold-sec",str(hold)],stdout=subprocess.PIPE,text=True)
        try:
            if "[sandbox]" not in app.stdout.readline():
                raise RuntimeError("local app failed to start")
            yield "http://127.0.0.1:"+str(port)+"/"
        finally:
            app.terminate()
            try:
                app.wait(timeout=5)
            except subprocess.TimeoutExpired:
                app.kill()
                app.wait()


def screenshot(page, folder, name):
    if folder:
        folder.mkdir(exist_ok=True,parents=True)
        page.screenshot(path=folder/(name+".png"),full_page=True)


def fits(page):
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def page_for(browser, url, width, height, errors, outbound):
    ctx=browser.new_context(viewport={"width":width,"height":height},locale="ja-JP",
        device_scale_factor=1,has_touch=width<=440,is_mobile=width<=440)
    def block_external(route):
        if route.request.url.startswith(url):
            route.continue_()
        else:
            outbound.append(route.request.url.split(":")[0])
            route.abort()
    ctx.route("**/*", block_external)
    page=ctx.new_page()
    page.on("pageerror",lambda exc:errors.append(str(exc)[:180]))
    page.set_default_timeout(6000)
    page.goto(url,wait_until="domcontentloaded")
    page.locator(".slot.free").first.wait_for(state="visible")
    return page


def verify_layout(browser, url, width, height, args, errors, outbound):
    page=page_for(browser,url,width,height,errors,outbound)
    mark(item(page,'.slot').count()==8 and fits(page), f"{width}: eight slots, no horizontal overflow")
    mark("練習" in item(page,"#mode").inner_text() and not item(page,"#invoicePane").is_visible(),
         f"{width}: no payable invoice in sandbox")
    if width==1280:
        screenshot(page,args.screenshots,"desktop")
    item(page,".slot.free").last.click()
    start=item(page,".chosen .at").inner_text()
    mark(item(page,"#range").inner_text().startswith(start), f"{width}: time selected correctly")
    item(page,"#reserve").click()
    visible(page,"#pay")
    mark(item(page,"#timer").is_visible() and fits(page) and "仮押さえ中" in item(page,"#stateLine").inner_text(),
         f"{width}: active hold countdown")
    page.reload()
    visible(page,"#pay")
    mark(item(page,"#range").inner_text().startswith(start), f"{width}: hold and time restored after reload")
    item(page,"#pay").click()
    visible(page,"#code")
    code=item(page,"#code").inner_text()
    mark(re.fullmatch(r"[A-F0-9]{4}(?:-[A-F0-9]{4}){2}",code) and not item(page,"#pay").is_visible() and fits(page),
         f"{width}: one desk code, payment action removed")
    if width<=440:
        box=item(page,"#code").bounding_box()
        mark(box is not None and box["y"]+box["height"]<=height,f"{width}: code visible on phone")
    if width==390:
        screenshot(page,args.screenshots,"mobile")
    item(page,"#check").click()
    expect(item(page,"#check")).to_be_enabled()
    mark(item(page,"#code").inner_text()==code and not item(page,"#pay").is_visible(),
         f"{width}: recheck retrieves only the original code; no repeat payment control")
    page.reload()
    visible(page,"#code")
    mark(item(page,"#code").inner_text()==code and item(page,"#recent button").count()==1,
         f"{width}: repeated view shows the original pass")
    item(page,"#language").click()
    mark("Booking confirmed" in item(page,"#stateLine").inner_text() and fits(page),
         f"{width}: English layout")
    item(page,"#events>summary").click()
    expect(item(page,"#audit")).to_contain_text("Booking confirmed")
    item(page,"#proof>summary").click()
    expect(item(page,"#proofText")).to_contain_text("0x7e9985")
    mark(fits(page) and item(page,"#code").inner_text()==code,
         f"{width}: preflight note isolated and long hash wraps")
    item(page,"#another").click()
    visible(page,"#reserve")
    mark(not item(page,"#ticket").is_visible() and item(page,"#recent button").count()==1,
         f"{width}: selecting another slot does not copy receipt")
    item(page,"#recent button").first.click()
    visible(page,"#code")
    mark(item(page,"#code").inner_text()==code, f"{width}: prior reservation accessible")
    page.context.close()


def verify_conflict(browser, url, args, errors, outbound):
    a=page_for(browser,url,1280,860,errors,outbound)
    b=page_for(browser,url,390,844,errors,outbound)
    target=item(a,'.slot.free').nth(1).get_attribute("data-slot")
    selector='.slot[data-slot="'+target+'"]'
    for p in (a,b):
        item(p,selector).click()
    item(a,"#reserve").click()
    visible(a,"#pay")
    item(b,"#reload").click()
    expect(item(b,selector)).to_be_disabled()
    mark(item(b,"#reserve").is_disabled() and "選択" in item(b,"#description").inner_text(),
         "competing claim does not silently change selected time")
    mark(not item(b,"#recentSection").is_visible() and not item(b,"#code").is_visible(),
         "private hold hidden from second session")
    item(a,"#lab>summary").click()
    item(a,"#receive").click()
    expect(item(a,"#stateLine")).to_have_text("受取処理中")
    mark(not item(a,"#code").is_visible(), "Received alone grants no code")
    item(a,"#expire").click()
    expect(item(a,"#stateLine")).to_contain_text("期限切れ")
    mark(not item(a,"#pay").is_visible() and not item(a,"#code").is_visible(), "issuer expiry removes simulated payment")
    item(b,"#reload").click()
    expect(item(b,selector)).to_be_enabled()
    item(b,selector).click()
    item(b,"#reserve").click()
    visible(b,"#pay")
    mark(item(b,selector).get_attribute('data-status')=='mine', "second user can reserve only after release")
    item(b,"#lab>summary").click()
    item(b,"#outage").click()
    expect(item(b,"#stateLine")).to_have_text("確認待ち")
    item(a,"#reload").click()
    expect(item(a,selector)).to_be_disabled()
    mark(not item(b,"#code").is_visible() and not item(b,"#invoicePane").is_visible(),
         "unavailable verification keeps the slot locked")
    b.context.set_offline(True)
    item(b,"#reload").click()
    visible(b,"#notice")
    mark(item(b,"#pay").is_disabled() and "再度支払わず" in item(b,"#notice").inner_text(),
         "offline action disabled and no-retry guidance shown")
    b.context.set_offline(False)
    expect(item(b,"#notice")).to_be_hidden(timeout=10000)
    expect(item(b,"#pay")).to_be_enabled()
    mark(item(b,"#stateLine").inner_text()=="確認待ち","reconnect checks status, never pays automatically")
    item(b,"#expire").click()
    expect(item(b,"#stateLine")).to_contain_text("期限切れ")
    a.context.close();b.context.close()


def verify_wall_timer(browser,url,errors,outbound):
    page=page_for(browser,url,390,844,errors,outbound)
    item(page,"#reserve").click()
    visible(page,"#timer")
    refsel='.slot.mine'
    slot=item(page,refsel).get_attribute("data-slot")
    expect(item(page,"#stateLine")).to_contain_text("期限切れ",timeout=29000)
    mark(not item(page,"#code").is_visible() and not item(page,"#pay").is_visible(),
         "15 s wall clock: actual UI poll → issuer Expired → no pass")
    selector='.slot[data-slot="'+slot+'"]'
    if item(page,selector).count():
        mark(item(page,selector).get_attribute('data-status') in ('free','closed'),"hold no longer owned after expiry")
    page.reload()
    visible(page,"#another")
    mark("期限切れ" in item(page,"#stateLine").inner_text(),"expired state persists across reload")
    page.context.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--chromium",type=Path,help="optional installed Chromium executable")
    parser.add_argument("--screenshots",type=Path,help="local folder for two sample-only screenshots")
    args=parser.parse_args()
    os.umask(0o077)
    errors,outbound=[],[]
    with sync_playwright() as pw:
        options={"headless":True}
        if args.chromium:
            options["executable_path"]=str(args.chromium.resolve(strict=True))
        browser=pw.chromium.launch(**options)
        print("Chromium",browser.version,flush=True)
        try:
            for wh in ((1280,844),(390,844),(320,670)):
                with launch_app() as url:
                    verify_layout(browser,url,*wh,args,errors,outbound)
            with launch_app() as url:
                verify_conflict(browser,url,args,errors,outbound)
            with launch_app(hold=15) as url:
                verify_wall_timer(browser,url,errors,outbound)
        finally:
            browser.close()
    mark(not errors,"no page errors" if not errors else "page errors: "+str(errors))
    mark(not outbound,"no off-device browser requests")
    print(f"{len(checks)} browser checks passed.",flush=True)
