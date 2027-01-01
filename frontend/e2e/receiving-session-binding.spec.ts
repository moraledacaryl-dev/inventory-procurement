import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { finishTemporaryPassword } from "./helpers/temporaryPassword";

const email=process.env.E2E_OWNER_EMAIL||"owner@example.com";
const password=process.env.E2E_OWNER_PASSWORD||"password123";
const csrf={"X-Requested-With":"HiddenOasisInventory"};

async function signIn(page:Page,user=email,secret=password){
  await page.goto("/login");
  await page.getByLabel("Email address").fill(user);
  await page.locator('input[name="password"]').fill(secret);
  await page.getByRole("button",{name:"Sign in",exact:true}).click();
}

async function prepareDraft(page:Page){
  await signIn(page);
  await expect(page).toHaveURL(/\/dashboard$/);
  // Only the eligible PO choice is fictional; the workspace's actual signed
  // session context comes from the real endpoint, and POST is never mocked.
  await page.route("**/api/v1/receiving/workspace?*",async route=>{
    const original=await route.fetch();
    if(!original.ok())return route.fulfill({response:original});
    const body=await original.json();
    body.purchase_orders=[{id:"stale-render-fixture",purchase_order_number:"PO-STALE-RENDER",
      supplier_id:"supplier",supplier_code:"SUP",supplier_name:"Fixture supplier",
      delivery_location_id:"location",delivery_location_code:"STORE",delivery_location_name:"Fixture store",
      expected_delivery_date:null,status:"approved",ordered_quantity:"5",received_quantity:"0",outstanding_quantity:"5",
      lines:[{id:"fixture-line",item_id:"fixture-item",sku:"FIXTURE",item_name:"Fixture item",ordered_quantity:"5",
        received_quantity:"0",returned_quantity:"0",outstanding_quantity:"5",returnable_quantity:"0",unit_price:"10"}]}];
    await route.fulfill({response:original,contentType:"application/json",body:JSON.stringify(body)});
  });
  await page.goto("/receiving");
  await page.getByRole("combobox",{name:"Purchase order",exact:true}).selectOption("stale-render-fixture");
  await page.getByRole("button",{name:"Next: count the delivery"}).click();
  await page.getByRole("spinbutton",{name:"Arrived today for Fixture item"}).fill("2");
  await page.getByText("Lot and expiry (if shown on package)").click();
  await page.getByRole("textbox",{name:"Lot number for Fixture item"}).fill("OLD-LOT-ONLY");
  await page.getByRole("textbox",{name:"Delivery reference"}).fill("OLD-DR-ONLY");
  await page.getByRole("button",{name:"Next: check details"}).click();
  await page.getByRole("button",{name:"Confirm this delivery"}).click();
  await expect(page.getByRole("alertdialog",{name:"Post this goods receipt?"})).toBeVisible();
}
async function submitStale(page:Page){
  const result=page.waitForResponse(response=>response.url().endsWith("/api/v1/receiving/purchase-orders/stale-render-fixture")&&response.request().method()==="POST");
  await page.getByRole("button",{name:"Post goods receipt"}).click();
  const response=await result;
  expect(response.status()).toBe(409);
  expect((await response.json()).detail.code).toBe("FORM_SESSION_CHANGED");
}

test("a new same-actor login requires explicit review of the previous receiving draft",async({page})=>{
  await prepareDraft(page);
  const otherTab=await page.context().newPage();
  try {
    await signIn(otherTab);
    await expect(otherTab).toHaveURL(/\/dashboard$/);
    await submitStale(page);
    await expect(page.getByText("Your sign-in changed",{exact:true})).toBeVisible();
    await expect(page.getByRole("button",{name:"Confirm this delivery"})).toBeDisabled();
    await page.getByRole("button",{name:"Review saved draft"}).click();
    await expect(page.getByRole("spinbutton",{name:"Arrived today for Fixture item"})).toHaveValue("2");
    await expect(page.getByRole("textbox",{name:"Delivery reference"})).toHaveValue("OLD-DR-ONLY");
    await expect(page.getByRole("button",{name:"Next: check details"})).toBeEnabled();
    await expect(page.getByRole("alertdialog")).toHaveCount(0);
    // Confirmation with a refreshed context would now reach normal business
    // validation. This fixture PO does not exist; it cannot post stock.
    await page.getByRole("button",{name:"Next: check details"}).click();
    await page.getByRole("button",{name:"Confirm this delivery"}).click();
    const latest=page.waitForResponse(r=>r.url().endsWith("/api/v1/receiving/purchase-orders/stale-render-fixture")&&r.request().method()==="POST");
    await page.getByRole("button",{name:"Post goods receipt"}).click();
    expect((await latest).status()).toBe(404);
  } finally {await otherTab.close()}
});

test("a different signed-in employee cannot inherit an already rendered goods receipt",async({page})=>{
  await prepareDraft(page);
  const id=randomUUID().slice(0,10), nextEmail="stale-form-"+id+"@example.com", temporary=randomUUID()+randomUUID();
  const locations=await page.request.get("/api/v1/locations");
  expect(locations.ok()).toBeTruthy();
  const available=await locations.json();
  const created=await page.request.post("/api/v1/users",{headers:csrf,data:{email:nextEmail,full_name:"Fictional second employee "+id,
    password:temporary,role:"inventory_manager",location_ids:[available[0].id]}});
  expect(created.status()).toBe(201);
  const otherTab=await page.context().newPage();
  try{
    await signIn(otherTab,nextEmail,temporary);
    await finishTemporaryPassword(otherTab,nextEmail,temporary);
    await submitStale(page);
    await expect(page.getByText("Account changed — draft cleared",{exact:true})).toBeVisible();
    await expect(page.getByText("OLD-DR-ONLY",{exact:true})).toHaveCount(0);
    await expect(page.getByRole("textbox",{name:"Delivery reference"})).toHaveCount(0);
    await expect(page.getByRole("button",{name:"Review saved draft"})).toHaveCount(0);
    await expect(page.getByRole("button",{name:"Reopen Receiving"})).toBeVisible();
  }finally{await otherTab.close()}
});
