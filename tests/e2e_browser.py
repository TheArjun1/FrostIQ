"""Browser walkthrough. Needs Playwright + Chromium. Run: python tests/e2e_browser.py"""
import os, subprocess, sys, tempfile, time
from pathlib import Path
from playwright.sync_api import sync_playwright
os.chdir(Path(__file__).resolve().parents[1])
DB=str(Path(tempfile.mkdtemp())/"e2e.db")
env=dict(os.environ, FROSTIQ_PASSWORD="e2e-local-pass")
proc=subprocess.Popen([sys.executable,"run.py","--port","8765","--db",DB],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
errors=[]; log=[]
def ok(m): log.append("PASS "+m); print("PASS",m,flush=True)
try:
    time.sleep(2)
    with sync_playwright() as p:
        b=p.chromium.launch(); pg=b.new_page(viewport={"width":1280,"height":900})
        pg.on("pageerror",lambda e:errors.append(str(e)))
        pg.on("console",lambda m: m.type=="error" and errors.append(m.text))
        pg.goto("http://127.0.0.1:8765/")
        pg.fill("#user","admin"); pg.fill("#pass","e2e-local-pass"); pg.click("text=Sign in")
        pg.wait_for_selector("text=Unresolved incidents"); ok("login and dashboard")
        pg.goto("http://127.0.0.1:8765/#/lab"); pg.wait_for_selector("select[name=device_id]")
        pg.select_option("select[name=scenario]","sustained"); pg.fill("input[name=interval_s]","1"); pg.click("button:has-text('Start')")
        ok("started sustained scenario from lab")
        pg.goto("http://127.0.0.1:8765/#/incidents")
        pg.wait_for_selector("text=INC-SHP-001-TMP",timeout=60000); ok("excursion incident appeared from simulated readings")
        pg.goto("http://127.0.0.1:8765/#/dashboard"); pg.wait_for_selector("text=SHP-004"); time.sleep(1); pg.screenshot(path="docs/screenshots/dashboard.png",full_page=True)
        pg.goto("http://127.0.0.1:8765/#/shipment/SHP-001"); pg.wait_for_selector("text=Temperature history"); time.sleep(1); pg.screenshot(path="docs/screenshots/shipment.png",full_page=True); ok("shipment detail with charts")
        pg.goto("http://127.0.0.1:8765/#/incidents"); pg.click("a:has-text('INC-SHP-001-TMP')"); pg.click("button:has-text('Acknowledge')")
        pg.wait_for_selector("td:has-text('Acknowledged')"); ok("acknowledged incident")
        pg.locator("input[type=checkbox]").first.check(); pg.wait_for_selector("text=marked done"); ok("checklist update in timeline")
        url=pg.url
        pg.goto("http://127.0.0.1:8765/#/lab"); pg.wait_for_selector("select[name=device_id]")
        pg.select_option("select[name=scenario]","normal"); pg.fill("input[name=interval_s]","1"); pg.click("button:has-text('Start')")
        pg.goto(url)
        for _ in range(30):
            pg.reload(); pg.wait_for_selector("text=Timeline")
            if pg.locator("text=condition cleared").count(): break
            time.sleep(1)
        else: raise AssertionError("never cleared")
        ok("condition cleared after recovery, incident still needs a human")
        pg.fill("textarea","Door seal replaced and verified"); pg.click("button:has-text('Resolve')"); pg.wait_for_selector("h2:has-text('Resolution')"); ok("resolved with note")
        pg.screenshot(path="docs/screenshots/incident.png",full_page=True)
        for route,marker in [("shipments","New shipment"),("devices","Register device"),("copilot","Choose an incident"),("analytics","device reliability"),("audit","Rejected messages"),("settings","pharma-2-8"),("twin/SHP-001","Play")]:
            pg.goto("http://127.0.0.1:8765/#/"+route); pg.wait_for_selector(f"text={marker}"); ok("page "+route)
        iid=url.split("/")[-1]
        pg.goto("http://127.0.0.1:8765/#/copilot/"+iid); pg.wait_for_selector("text=DATA IS SIMULATED"); ok("grounded incident summary")
        pg.goto("http://127.0.0.1:8765/#/shipments"); pg.fill("input[name=shipment_id]","SHP-900"); pg.fill("input[name=product]","<img src=x onerror=alert(1)>"); pg.click("button:has-text('Create')"); pg.wait_for_selector("td:has-text('<img src=x')"); assert pg.locator("main img").count()==0; ok("created shipment; HTML input shown as text")
        pg.goto("http://127.0.0.1:8765/#/devices"); pg.fill("input[name=device_id]","e2e-dev-1"); pg.click("button:has-text('Register')")
        pg.wait_for_selector("text=New API key for e2e-dev-1"); assert pg.locator("code").inner_text().startswith("fq_"); ok("device registered, API key shown once")
        pg.goto("http://127.0.0.1:8765/#/lab"); pg.goto("http://127.0.0.1:8765/#/devices"); pg.wait_for_selector("text=Register device")
        assert pg.locator("code").count()==0; ok("API key not shown again after reload")
        pg.set_viewport_size({"width":390,"height":800}); pg.goto("http://127.0.0.1:8765/#/dashboard"); pg.wait_for_selector("text=Critical alerts"); time.sleep(1)
        w=pg.evaluate("document.documentElement.scrollWidth"); assert w<=400,w; ok("mobile width without page overflow"); pg.screenshot(path="docs/screenshots/mobile.png")
        b.close()
finally:
    proc.terminate(); out=proc.communicate(timeout=10)[0]
print("browser errors:",errors)
print("server error lines:",[l for l in out.splitlines() if "failed" in l or "ERROR" in l or "Traceback" in l])
print("local alerts:",sum("[local alert]" in l for l in out.splitlines()))
if errors: sys.exit("browser errors found")
