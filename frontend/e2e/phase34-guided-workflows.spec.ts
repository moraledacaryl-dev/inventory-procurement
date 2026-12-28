import { expect, test } from "@playwright/test";

const email=process.env.E2E_OWNER_EMAIL||"owner@example.com";
const password=process.env.E2E_OWNER_PASSWORD||"password123";

async function signIn(page:import("@playwright/test").Page){
  await page.goto("/login");
  await page.getByLabel("Email address").fill(email);
  await page.locator('input[name="password"]').fill(password);
  await page.getByRole("button",{name:"Sign in"}).click();
  await expect(page).toHaveURL(/\/dashboard$/);
}

test("receiving shows choose, count and review steps without posting stock",async({page})=>{
  await signIn(page);
  await page.goto("/receiving");
  await expect(page.getByRole("heading",{name:"Step 1: Which order arrived?"})).toBeVisible();
  await expect(page.getByRole("link",{name:/Manage owner expected deliveries/})).toHaveAttribute("href","/expected-deliveries");
  await expect(page.getByRole("link",{name:/Assigned owner delivery/})).toHaveAttribute("href","https://operations.hiddenoasis.app/expected-deliveries");
  const overview=page.locator(".receiving-overview");
  await expect(overview).not.toHaveAttribute("open","");
  expect(await page.locator(".guided-receiving").evaluate((node)=>Boolean(node.compareDocumentPosition(document.querySelector(".receiving-overview")!)&Node.DOCUMENT_POSITION_FOLLOWING))).toBeTruthy();
  await overview.locator("summary").click();
  await expect(overview.getByText("Receivable POs",{exact:true})).toBeVisible();
  await overview.locator("summary").click();
  for(const viewport of [{width:1536,height:864},{width:1024,height:768},{width:810,height:1080},{width:390,height:844}]){
    await page.setViewportSize(viewport);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth)).toBeLessThanOrEqual(2);
  }
  const next=page.getByRole("button",{name:"Next: count the delivery"});
  await expect(next).toBeDisabled();
  const options=page.getByRole("combobox",{name:"Purchase order"}).locator("option");
  if(await options.count()>1){
    await page.getByRole("combobox",{name:"Purchase order"}).selectOption({index:1});
    await next.click();
    await expect(page.getByRole("heading",{name:"Step 2: What actually arrived?"})).toBeVisible();
    await expect(page.getByRole("button",{name:"Next: check details"})).toBeDisabled();
    await expect(page.getByText(/Supplier delivery receipt \(DR\) number/)).toBeVisible();
  }
});

test("purchasing tabs work with left/right keyboard arrows",async({page})=>{
  await signIn(page);
  await page.goto("/purchasing");
  const first=page.getByRole("tab",{name:"To order"});
  await first.focus();
  await page.keyboard.press("ArrowRight");
  const second=page.getByRole("tab",{name:"Requests for approval"});
  await expect(second).toBeFocused();
  await expect(second).toHaveAttribute("aria-selected","true");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab",{name:"Quotes & orders"})).toHaveAttribute("aria-selected","true");
});

test("stock modal keeps keyboard focus and restores the previous button",async({page})=>{
  await signIn(page);
  await page.goto("/stock");
  await page.locator(".stock-guided-action > summary").click();
  await expect(page.getByRole("group",{name:"What happened to the stock?"})).toBeVisible();
  await page.locator('select[name="location"]').selectOption({index:1});
  await page.locator('select[name="item"]').selectOption({index:1});
  await page.locator('input[name="quantity"]').fill("1");
  const trigger=page.getByRole("button",{name:"Check before posting"});
  await trigger.click();
  const dialog=page.getByRole("alertdialog",{name:"Post this stock transaction?"});
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("button",{name:"Cancel"})).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(dialog.getByRole("button",{name:"Post transaction"})).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

test("a blind count hides live quantities and prevents submitting unsaved changes",async({page})=>{
  const login=await page.request.post("/api/v1/auth/login",{data:{email,password}});
  expect(login.ok()).toBeTruthy();
  const token=(await login.json()).access_token as string;
  const headers={Authorization:`Bearer ${token}`};
  const locResponse=await page.request.get("/api/v1/locations",{headers});
  expect(locResponse.ok()).toBeTruthy();
  const locations=(await locResponse.json()) as {id:string;is_active:boolean}[];
  const location=locations.find(loc=>loc.is_active);
  expect(location).toBeTruthy();
  const created=await page.request.post("/api/v1/counts",{headers,data:{location_id:location!.id,blind_count:true,approval_threshold:0}});
  expect(created.ok()).toBeTruthy();
  const count=await created.json();
  await signIn(page);
  await page.goto(`/counts/${count.id}`);
  await expect(page.getByRole("heading",{name:"Step 1: Count the items"})).toBeVisible();
  await expect(page.getByRole("columnheader",{name:"Live"})).toHaveCount(0);
  await expect(page.getByRole("columnheader",{name:"Changed during count"})).toHaveCount(0);
  const countInput=page.locator(".count-input").first();
  await expect(countInput).toBeVisible();
  await countInput.fill("0");
  await expect(page.getByRole("button",{name:"Submit saved count"})).toBeDisabled();
  await expect(page.getByRole("button",{name:"Save & next"})).toBeEnabled();
});

test("mobile receiving item rows show readable labels and fit the viewport",async({page},testInfo)=>{
  test.skip(!testInfo.project.name.includes("mobile"),"Mobile-only check");
  await signIn(page);
  await page.goto("/receiving");
  const selector=page.getByRole("combobox",{name:"Purchase order"});
  if(await selector.locator("option").count()>1){
    await selector.selectOption({index:1});
    await page.getByRole("button",{name:"Next: count the delivery"}).click();
    const cell=page.locator(".guided-line-table td[data-label]").first();
    await expect(cell).toBeVisible();
    await expect(cell).toHaveCSS("display","grid");
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(2);
  }
});


test("staff requests distinguish history failure from empty and bind the current actor",async({page})=>{
  await signIn(page);
  const user=await (await page.request.get("/api/v1/auth/me")).json();
  let historyFails=true,posts=0;
  await page.route(/\/api\/v1\/staff-stock-requests(?:\/catalog)?(?:\?|$)/,async route=>{
    const request=route.request();
    expect(request.headers()["x-inventory-request-actor"]).toBe(user.id);
    if(request.method()==="POST"){
      posts++;
      return route.fulfill({status:409,json:{detail:"Your signed-in account changed. Reopen Request stock before continuing."}});
    }
    if(new URL(request.url()).pathname.endsWith("/catalog"))return route.fulfill({json:{locations:[{id:"synthetic-store",name:"Kitchen"}],location_id:"synthetic-store",items:[{id:"synthetic-item",name:"Flour",unit:"G",precision:0}]}});
    return route.fulfill(historyFails?{status:503,json:{detail:"History temporarily unavailable"}}:{json:[{id:"synthetic-request",reference:"PR-SR-synthetic",status:"submitted",location_id:"synthetic-store",location_name:"Kitchen",note:"Low stock",lines:[{item_id:"synthetic-item",item_name:"Flour",quantity:"400"}]}]});
  });
  await page.goto("/stock-requests");
  await expect(page.getByText(/Request history unavailable/)).toBeVisible();
  await expect(page.getByText("No requests yet.")).toHaveCount(0);
  historyFails=false;
  await page.getByRole("button",{name:"Refresh requests"}).click();
  await expect(page.getByText("Waiting for manager")).toBeVisible();
  await expect(page.getByText("Reference: PR-SR-synthetic")).toBeVisible();
  await page.getByLabel("Item",{exact:true}).selectOption("synthetic-item");
  await page.getByLabel(/Quantity/).fill("400");
  for(const viewport of [{width:1536,height:864},{width:810,height:1080},{width:390,height:844}]){
    await page.setViewportSize(viewport);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth)).toBeLessThanOrEqual(2);
  }
  await page.getByRole("button",{name:"Send request"}).click();
  await expect(page.getByRole("button",{name:"Reopen Request stock"})).toBeVisible();
  await expect(page.getByText("Reference: PR-SR-synthetic")).toHaveCount(0);
  expect(posts).toBe(1);
});


test("owner requisitions open an exact canonical request without querying reorder planning",async({page})=>{
  await signIn(page);
  const records=[
    {id:"fictional-req-a",requisition_number:"PR-SR-fixture-a",department:"Kitchen",location_id:null,needed_by:null,justification:"Flour running low",status:"submitted",requested_by_user_id:null,operations_requester_id:17,operations_requester_name:"Fictional requester",approved_by_user_id:null,approved_at:null,created_at:"2026-12-28T00:00:00Z",estimated_value:"40",lines:[{id:"line-a",item_id:"flour",sku:"FLOUR",item_name:"All-purpose flour",quantity:"400",estimated_unit_cost:"0.1",notes:null}]},
    {id:"fictional-req-b",requisition_number:"PR-SR-fixture-b",department:"Housekeeping",location_id:null,needed_by:null,justification:"Guest soap",status:"approved",requested_by_user_id:null,operations_requester_id:null,operations_requester_name:null,approved_by_user_id:null,approved_at:null,created_at:"2026-12-28T00:00:00Z",estimated_value:"20",lines:[{id:"line-b",item_id:"soap",sku:"SOAP",item_name:"Guest soap",quantity:"2",estimated_unit_cost:"10",notes:null}]},
  ];
  let failQueue=false,planningCalls=0,posts=0;
  await page.route(/\/api\/v1\/procurement\/planning(?:\?|$)/,route=>{planningCalls++;return route.fulfill({status:503,json:{detail:"Planning unavailable"}})});
  await page.route(/\/api\/v1\/procurement\/requisitions\/workspace(?:\?|$)/,route=>route.fulfill(failQueue?{status:503,json:{detail:"Queue unavailable"}}:{json:records}));
  page.on("request",request=>{if(request.method()==="POST"&&request.url().includes("/requisitions/"))posts++});
  await page.goto("/purchasing?view=requisitions&request=fictional-req-a");
  await expect(page.getByRole("link",{name:"PR-SR-fixture-a"})).toBeVisible();
  await expect(page.getByRole("link",{name:"PR-SR-fixture-b"})).toHaveCount(0);
  expect(planningCalls).toBe(0);
  await page.getByText("FLOUR × 400",{exact:true}).click();
  await expect(page.getByText("All-purpose flour · 400")).toBeVisible();
  await page.getByRole("link",{name:"Show all requests"}).click();
  await expect(page.getByRole("link",{name:"PR-SR-fixture-b"})).toBeVisible();
  await page.getByLabel("Find a request").fill("flour");
  await expect(page.getByRole("link",{name:"PR-SR-fixture-b"})).toHaveCount(0);
  await page.getByRole("button",{name:"Clear filters"}).click();
  await page.getByLabel("Request status").selectOption("approved");
  await expect(page.getByRole("link",{name:"PR-SR-fixture-a"})).toHaveCount(0);
  await expect(page.getByRole("link",{name:"PR-SR-fixture-b"})).toBeVisible();
  failQueue=true;
  await page.getByRole("button",{name:"Refresh requests"}).click();
  await expect(page.getByText(/Request queue unavailable/)).toBeVisible();
  await expect(page.getByRole("link",{name:"PR-SR-fixture-b"})).toHaveCount(0);
  expect(posts).toBe(0);
  expect(planningCalls).toBe(0);
});
