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

test("an old count-desk form cannot start a count under a replacement employee",async({page,baseURL})=>{
  if(!baseURL||!["127.0.0.1","localhost"].includes(new URL(baseURL).hostname))throw new Error("Synthetic loopback app required");
  await signIn(page);
  await expect(page).toHaveURL(/\/dashboard$/);
  const actorResponse=await page.request.get("/api/v1/auth/me");
  expect(actorResponse.ok()).toBeTruthy();
  const actor=(await actorResponse.json()).id;
  const locationResponse=await page.request.get("/api/v1/locations");
  expect(locationResponse.ok()).toBeTruthy();
  const locations=await locationResponse.json();
  const location=locations.find((row:{is_active:boolean})=>row.is_active);
  expect(location).toBeTruthy();

  const unique=randomUUID().slice(0,10), nextEmail="count-switch-"+unique+"@example.com", temporary=randomUUID()+randomUUID();
  const created=await page.request.post("/api/v1/users",{headers:csrf,data:{email:nextEmail,full_name:"Fictional replacement "+unique,
    password:temporary,role:"inventory_manager",location_ids:[location.id]}});
  expect(created.status()).toBe(201);

  await page.goto("/counts");
  await page.getByText("Start a new count",{exact:true}).click();
  await page.locator('select[name="location_id"]').selectOption(location.id);
  await page.locator('textarea[name="notes"]').fill("Old employee draft "+unique);
  const otherTab=await page.context().newPage();
  try{
    await signIn(otherTab,nextEmail,temporary);
    await finishTemporaryPassword(otherTab,nextEmail,temporary);
    const replacement=await otherTab.request.get("/api/v1/auth/me");
    expect(replacement.ok()).toBeTruthy();
    expect((await replacement.json()).id).not.toBe(actor);
    const response=page.waitForResponse(r=>r.url().endsWith("/api/v1/counts")&&r.request().method()==="POST");
    await page.getByRole("button",{name:"Start counting items"}).click();
    const result=await response;
    expect(result.request().headers()["x-inventory-count-actor"]).toBe(actor);
    expect(result.status()).toBe(409);
    await expect(page.getByText("Your signed-in account changed. Reopen Counts before saving.")).toBeVisible();
    await expect(page).toHaveURL(/\/counts$/);
  }finally{await otherTab.close();}
});
