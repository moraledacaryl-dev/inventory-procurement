import { passwordFor, finishTemporaryPassword } from "./helpers/temporaryPassword";
import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
const email = process.env.E2E_OWNER_EMAIL, password = process.env.E2E_OWNER_PASSWORD;
test.skip(!email || !password, "Explicit isolated acceptance credentials required");
test.use({ extraHTTPHeaders: { "X-Requested-With": "HiddenOasisInventory" } });
async function login(page: Page, user = email!, secret = password!) {
  await page.goto("/login"); await page.getByLabel("Email address").fill(user); await page.locator('input[name="password"]').fill(passwordFor(user,secret));
  await page.getByRole("button", { name: "Sign in" }).click(); await finishTemporaryPassword(page,user,secret); await expect(page).toHaveURL(/\/(dashboard|counts)$/);
}
async function capture(page: Page, project: string, name: string) {
  if (!process.env.CHECKLIST_EVIDENCE_DIR) return;
  await page.evaluate(() => { (document.activeElement as HTMLElement | null)?.blur(); window.scrollTo(0, 0); });
  await mkdir(process.env.CHECKLIST_EVIDENCE_DIR, { recursive: true });
  await writeFile(path.join(process.env.CHECKLIST_EVIDENCE_DIR, `${project}-${name}.png`), await page.screenshot({ fullPage: true }));
}
test("counter sees ingredient names, records raw and prepared stock, resumes and hands over without posting", async ({ page }, info) => {
  test.setTimeout(120_000); await login(page);
  const initialItems = await (await page.request.get("/api/v1/items")).json();
  if (process.env.E2E_EXPECT_EMPTY_CATALOGUE) expect(initialItems).toHaveLength(0);
  const run = randomUUID().slice(0, 8), secret = randomUUID() + randomUUID();
  const location = await (await page.request.post("/api/v1/locations", { data: { code: `LIST-${run}`, name: `Synthetic checklist area ${run}` } })).json();
  const user = `checklist-${run}@example.com`;
  expect((await page.request.post("/api/v1/users", { data: { email: user, full_name: "Synthetic checklist counter", password: secret, role: "counter", location_ids: [location.id] } })).status()).toBe(201);
  await login(page, user, secret);
  await page.getByText("Browse ingredient and prepared-stock names", { exact: true }).click();
  const checklist = page.getByRole("region", { name: "Ingredient counting checklist" });
  const source = await (await page.request.get("/api/v1/counts/ingredient-checklist")).json();
  await expect(checklist.getByText(`${source.total} names available`, { exact: true })).toBeVisible();
  const produce = checklist.getByRole("button",{name:"Produce",exact:true});
  await produce.click();
  await expect(produce).toHaveAttribute("aria-pressed","true");
  await expect(checklist.getByLabel("Ingredient category")).toHaveValue("Produce");
  await checklist.getByLabel("Search ingredients and preparations").fill("Fresh garlic");
  await expect(checklist.getByRole("cell", { name: "Fresh garlic Produce" })).toBeVisible();
  await checklist.getByLabel("Ingredient category").selectOption("");
  await expect(checklist.getByLabel("Search ingredients and preparations")).toHaveValue("Fresh garlic");
  await capture(page, info.project.name, "counter-visible-ingredients");
  const count = await (await page.request.post("/api/v1/counts", { data: { location_id: location.id, notes: "Synthetic browser stocktake only" } })).json();
  await page.goto(`/counts/${count.id}`);
  await checklist.getByRole("link",{name: "Open missing-item form"}).click();
  await expect(page.locator("#report-count-observation")).toHaveAttribute("open","");
  await page.locator("#report-count-observation summary").click();
  await checklist.getByLabel("Search ingredients and preparations").fill("Whole shell eggs");
  await checklist.getByRole("button",{name:"Record Whole shell eggs",exact:true}).click();
  await expect(checklist.locator("form").getByLabel("Actual count unit")).toHaveValue("pieces");
  await expect(checklist.locator("form").getByLabel("Observed quantity (blank if unknown)")).toHaveValue("");
  await checklist.locator("form").getByRole("button",{name:"Close entry"}).click();
  await checklist.getByLabel("Search ingredients and preparations").fill("Fresh garlic");
  await checklist.getByRole("button", { name: "Record Fresh garlic", exact: true }).click();
  let form = checklist.locator("form");
  await expect(form.getByLabel("Actual count unit")).toHaveValue("g");
  await form.getByLabel("Observed quantity (blank if unknown)").fill("1.25"); await form.getByLabel("Actual count unit").fill("kg");
  await form.getByLabel("Actual shelf or area").fill("Synthetic dry shelf"); await form.getByLabel("Brand and pack label, if known").fill("Synthetic actual label");
  await expect(form.getByText("1250 g equivalent.",{exact:false})).toBeVisible();
  await expect(form.getByLabel("Unopened packs")).toHaveCount(0);
  await expect(form.getByLabel("Actual count unit")).toHaveValue("kg");
  await expect(form.getByLabel("Observed quantity (blank if unknown)")).toHaveValue("1.25");
  await form.getByRole("button", { name: "Save ingredient observation" }).click();
  await expect(checklist.getByText("Fresh garlic: observation saved.", { exact: false })).toBeVisible();
  await expect(checklist.getByRole("button", { name: "Record Fresh garlic", exact: true })).toContainText("1 saved");
  await expect(checklist.getByRole("button", { name: "Record Fresh garlic", exact: true }).locator("time")).toContainText("PHT");
  await expect(checklist.getByLabel("Search ingredients and preparations")).toHaveValue("Fresh garlic");
  await checklist.getByLabel("Ingredient category").selectOption("");
  await checklist.getByLabel("Search ingredients and preparations").fill("all-purpose cream");
  await checklist.getByRole("button",{name:"Record Dairy all-purpose cream",exact:true}).click();
  await expect(form.getByLabel("Unit on the label")).toHaveValue("mL");
  await expect(form.getByLabel("Actual shelf or area")).toHaveValue("Synthetic dry shelf");
  await form.getByLabel("Unopened packs").fill("2");
  await form.getByLabel("Net amount per pack").fill("250");
  await expect(form.getByText("Total: 500 mL",{exact:true})).toBeVisible();
  await expect(form.getByText("Unopened only",{exact:false})).toBeVisible();
  await expect(form.getByLabel("Amount left in opened packs (mL)",{exact:false})).toHaveCount(0);
  await form.getByRole("button",{name:"Add opened amount",exact:true}).click();
  await form.getByLabel("Amount left in opened packs (mL)",{exact:false}).fill("125");
  await expect(form.getByText("Total: 625 mL",{exact:true})).toBeVisible();
  await form.getByRole("button",{name:"Skip opened amount",exact:true}).click();
  await expect(form.getByText("Total: 500 mL",{exact:true})).toBeVisible();
  await form.getByText("Optional product name, lot, expiry or note",{exact:true}).click();
  await form.getByLabel("Expiry date, if printed").fill("2027-01-12");
  await form.getByRole("button",{name:"Save ingredient observation"}).click();
  await expect(checklist.getByText("Dairy all-purpose cream: observation saved.",{exact:false})).toBeVisible();
  await checklist.getByRole("button",{name:"Record Dairy all-purpose cream",exact:true}).click();
  await form.getByLabel("Unopened packs").fill("1");
  await form.getByLabel("Net amount per pack").fill("250");
  await form.getByRole("button",{name:"Add opened amount",exact:true}).click();
  await form.getByLabel("Amount left in opened packs (mL)",{exact:false}).fill("100");
  await expect(form.getByText("Total: 350 mL",{exact:true})).toBeVisible();
  await form.getByText("Optional product name, lot, expiry or note",{exact:true}).click();
  await form.getByLabel("Expiry date, if printed").fill("2027-01-22");
  await form.getByRole("button",{name:"Save ingredient observation"}).click();
  await expect(checklist.getByText("Dairy all-purpose cream: observation saved.",{exact:false})).toBeVisible();
  await checklist.getByLabel("Stock type").selectOption("STOCKED_SEMI"); await checklist.getByLabel("Search ingredients and preparations").fill("Roasted garlic paste");
  await checklist.getByRole("button", { name: "Record Roasted garlic paste", exact: true }).click(); form = checklist.locator("form");
  await form.getByLabel("Observed quantity (blank if unknown)").fill("0"); await form.getByLabel("Actual count unit").fill("g");
  await form.getByLabel("Actual shelf or area").fill("Synthetic prepared stock shelf"); await form.getByLabel("Physical stock form").selectOption("Prepared: sauce or mixture");
  await form.getByLabel("Actual batch label / current or trial").fill("CURRENT-CONTROL-SYNTHETIC");
  await expect(page.getByRole("button", { name: "Send observations for review" })).toBeDisabled();
  await form.getByRole("button", { name: "Save ingredient observation" }).click();
  await expect(checklist.getByText("Roasted garlic paste: observation saved.", { exact: false })).toBeVisible(); await page.reload();
  await expect(page.getByText("Observed: 1.25 kg", { exact: false })).toBeVisible(); await expect(page.getByText("Observed: 0 g", { exact: false })).toBeVisible();
  await expect(page.getByText(/Observed: 500 mL.*2027-01-12/)).toBeVisible();
  await expect(page.getByText(/Observed: 350 mL.*2027-01-22/)).toBeVisible();
  await capture(page, info.project.name, "saved-checklist-count");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 2)).toBeTruthy();
  await page.getByRole("button", { name: "Send observations for review" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Send observations", exact: true }).click();
  await expect(page.getByText("Survey is with the supervisor", { exact: true })).toBeVisible();
  expect(await checklist.getByRole("button", { name: /^Record / }).count()).toBe(0);
  const detail = await (await page.request.get(`/api/v1/counts/${count.id}/detail`)).json();
  expect(detail.exceptions.find((row: {item_name:string}) => row.item_name==="Fresh garlic")).toMatchObject({
    observed_unit:"kg", saved_at:expect.stringMatching(/T.+(?:Z|\+00:00)$/), physical_observation:expect.objectContaining({quantity:"1.25",review_key:"RM-036"})
  });
  expect(detail.status).toBe("survey_review"); expect(detail.posted_document_id).toBeNull(); expect(detail.exceptions).toHaveLength(4);
  const cream = detail.exceptions.filter((row: {item_name:string}) => row.item_name==="Dairy all-purpose cream");
  expect(cream).toHaveLength(2);
  expect(cream.map((row:{observed_unit:string;count_note:string;physical_observation:{quantity:string;review_key:string;expiry_date:string}}) => ({
    unit:row.observed_unit, quantity:Number(row.physical_observation.quantity), date:row.physical_observation.expiry_date,
    key:row.physical_observation.review_key, unopenedOnly:row.count_note.includes("Unopened only; opened stock not included."),
  }))).toEqual(expect.arrayContaining([
    {unit:"mL",quantity:500,date:"2027-01-12",key:"RM-066",unopenedOnly:true},
    {unit:"mL",quantity:350,date:"2027-01-22",key:"RM-066",unopenedOnly:false},
  ]));
  expect(detail.lines.every((line: { counted_quantity: string | null }) => line.counted_quantity === null)).toBeTruthy();
  expect(JSON.stringify(detail)).not.toContain("average_cost"); expect((await page.request.get("/api/v1/items")).status()).toBe(403);
  await login(page); await page.goto(`/counts/${count.id}`); await expect(page.getByRole("button", { name: "Return survey for counting" })).toBeVisible();
  await expect(page.getByText(/Observed: 500 mL.*2027-01-12/)).toBeVisible();
  await expect(page.getByText(/Observed: 350 mL.*2027-01-22/)).toBeVisible();
  page.once("dialog", async dialog => { await dialog.accept("Synthetic second pass for unit verification"); });
  await page.getByRole("button", { name: "Return survey for counting" }).click(); await expect(page.getByText("Survey returned to staff", { exact: true })).toBeVisible();
  // Other specs can create unrelated synthetic SKUs in the shared database.
  const recordedNames = new Set(["Fresh garlic","Dairy all-purpose cream","Roasted garlic paste"]);
  const affectedItems = (items:{id:string;name:string}[]) => items.filter(item => recordedNames.has(item.name)).map(item => item.id).sort();
  const finalItems = await (await page.request.get("/api/v1/items")).json();
  expect(affectedItems(finalItems)).toEqual(affectedItems(initialItems));
});
