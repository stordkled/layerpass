"""Optional real-clock check via two isolated local sandbox instances. No network or money.

A customer redeems one code; another code in a separate temporary ledger is
left unused and must expire. The clock is never mocked. Budget up to 22 minutes.
"""
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime, timezone, timedelta
import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time

from playwright.sync_api import sync_playwright, expect
from ui_check import page_for, mark, checks

BASE=Path(__file__).resolve().parents[1]
JST=timezone(timedelta(hours=9))


def before(page, when):
    while (remaining:=when-time.time())>0:
        # Keep the browser event loop alive throughout this real-time test.
        page.wait_for_timeout(min(5000,max(20,int(remaining*1000))))


def stamp():
    return datetime.now(JST).isoformat(timespec="seconds")


def start(stack,db):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    cmd=[sys.executable,"-B",str(BASE/"app.py"),"--mode","sandbox",
         "--port",str(port),"--hold-sec","45","--db",str(db)]
    server=subprocess.Popen(cmd,stdout=subprocess.PIPE,text=True)
    stack.callback(server.wait,10)
    stack.callback(server.terminate)
    if "[sandbox]" not in server.stdout.readline():
        raise RuntimeError("Sandbox did not start")
    return "http://127.0.0.1:"+str(port)+"/",cmd


def redeem(cmd,code):
    action=subprocess.run(cmd+["--redeem"],input=code+"\n",capture_output=True,text=True,timeout=16)
    if action.returncode==0 and "ADMITTED in sandbox" in action.stdout:
        return "admitted"
    if action.returncode==1 and "NOT ADMITTED" in action.stdout:
        return "too_late_or_early" if "outside_window" in action.stdout else "used"
    raise RuntimeError("unexpected desk result")


def check(binary):
    os.umask(0o077)
    errors,external=[],[]
    with ExitStack() as stack:
        tmp=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        shell=stack.enter_context(sync_playwright())
        opts={"headless":True}
        if binary:opts["executable_path"]=str(binary)
        browser=shell.chromium.launch(**opts)
        stack.callback(browser.close)
        samples=[]
        # Never hide a real-time boundary behind an altered clock.
        start_at=(int(time.time())//600+1)*600
        if start_at-time.time()<90:
            start_at+=600
        for i in range(2):
            url,cmd=start(stack,tmp/f"desk{i}.sqlite")
            page=page_for(browser,url,390,844,errors,external)
            page.locator('.slot[data-slot="'+str(start_at)+'"]').click()
            page.locator("#reserve").click()
            page.locator("#pay").click()
            expect(page.locator("#code")).to_be_visible()
            code=page.locator("#code").inner_text()
            if len(code)!=14:raise RuntimeError("desk code not rendered")
            mark(redeem(cmd,code)=="too_late_or_early",f"ledger {i}: cannot redeem before slot")
            samples.append((page,cmd,code))
        print(stamp(),"real start",datetime.fromtimestamp(start_at,JST).isoformat(),"waiting for the selected slot",flush=True)
        before(samples[0][0],start_at+1.25)
        used,desk,code=samples[0]
        expires,desk2,code2=samples[1]
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes=list(pool.map(lambda _:redeem(desk,code),range(8)))
        mark(outcomes.count("admitted")==1 and outcomes.count("used")==7,stamp()+": 8 concurrent redemptions, one admission")
        used.reload()
        expect(used.locator("#stateLine")).to_have_text("使用済み")
        mark(not used.locator("#code").is_visible() and not used.locator("#code").inner_text(),
             "used code removed on actual browser reload")
        expires.reload()
        expect(expires.locator("#eligibility")).to_contain_text("現在")
        mark(expires.locator("#code").is_visible(),"other isolated booking remains usable")
        board=subprocess.check_output(desk+["--board"],text=True)
        mark("USED" in board and code.replace("-","") not in board and code not in board,
             "desk schedule shows USED without the code")
        print(stamp(),"waiting for the real 10-minute end",flush=True)
        before(expires,start_at+601.25)
        mark(redeem(desk2,code2)=="too_late_or_early",stamp()+": unredeemed pass rejected after 10 minutes")
        expires.reload()
        expect(expires.locator("#description")).to_contain_text("終了")
        mark(not expires.locator("#code").is_visible() and not expires.locator("#code").inner_text(),
             "out-of-window code removed from the page")
        mark(not errors and not external,"browser had no errors and made no requests outside loopback")
        print(f"{len(checks)} real-time acceptance checks passed.",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--chromium",type=Path)
    args=parser.parse_args()
    check(args.chromium.resolve(strict=True) if args.chromium else None)
