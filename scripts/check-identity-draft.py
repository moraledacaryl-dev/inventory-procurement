"""Run against a fresh local training build with both draft flags enabled."""
from pathlib import Path
import sys
import json
from playwright.sync_api import sync_playwright, expect

key = (Path(sys.argv[1]) / "manager-key").read_text().strip()
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=sys.argv[2])
    for width, role in [(1366,"owner"),(768,"owner"),(768,"receiver"),(768,"procurement_officer"),(768,"inventory_manager")]:
        page = browser.new_page(viewport={"width":width,"height":960}, has_touch=width==768)
        page.set_default_timeout(8000)
        page.goto("http://127.0.0.1:3400/")
        page.get_by_label("Your name").fill("Demo learner")
        page.get_by_label("Your training responsibilities").select_option("role-"+role)
        page.get_by_text("Start training",exact=True).click()
        expect(page.get_by_text("Welcome back,",exact=False)).to_be_visible()
        draft = page.get_by_text("Owner draft",exact=False)
        if role != "owner":
            expect(draft).to_have_count(0)
            expect(page.locator("aside .training-lesson-title").first).to_be_visible()
            response = page.request.post("http://127.0.0.1:3400/api/v1/training/owner-ingredient-identities",
                headers={"X-Requested-With":"HiddenOasisInventory","X-Training-Manager-Key":key},data={"action":"open"})
            assert response.status == 403, response.status
        else:
            draft.click()
            box = page.locator("details").filter(has_text="Owner draft")
            box.get_by_text("Watch demo").click()
            expect(box.get_by_role("button", name="The cost is unknown", exact=True)).to_have_count(0)
            expect(box.get_by_text("The item is free")).to_be_visible(timeout=32000)
            box.get_by_text("The item is free").click()
            expect(box.get_by_text("Not verified means the cost is unknown, not free. Choose the other answer.", exact=True)).to_be_visible()
            expect(box.get_by_label("Trainer key")).to_have_count(0)
            box.get_by_role("button", name="The cost is unknown", exact=True).click()
            box.get_by_label("Trainer key").fill(key)
            box.get_by_text("Open practice").click()
            with page.expect_download() as download:
                box.get_by_text("Download sample JSON").click()
            sample = download.value.path()
            rows = json.loads(sample.read_text())
            box.get_by_text("Open import").click()
            chooser = box.get_by_label("Approved ingredient JSON file")
            chooser.set_input_files({"name":"duplicate.json", "mimeType":"application/json",
                                     "buffer":json.dumps([rows[0]]*2).encode()})
            box.get_by_text("Preview identities").click()
            expect(box.get_by_text("Duplicate or ambiguous",exact=False)).to_be_visible()
            for i in (2,0):
                chooser.set_input_files([])
                chooser.set_input_files({"name":"practice-ingredients.json", "mimeType":"application/json",
                                         "buffer":sample.read_bytes()})
                expect(box.get_by_text("practice-ingredients.json",exact=False)).to_be_visible()
                box.get_by_text("Preview identities").click()
                expect(box.get_by_text("Not verified",exact=True)).to_have_count(2)
                expect(box.get_by_text(f"{i} new ·",exact=False)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                submit = box.get_by_text("Create approved identities")
                expect(submit).to_be_disabled()
                box.get_by_role("checkbox").check()
                submit.click()
                expect(box.get_by_text(f"Created {i} item identities.",exact=False)).to_be_visible()
        print(width,role,"passed",flush=True)
        page.close()
    browser.close()
