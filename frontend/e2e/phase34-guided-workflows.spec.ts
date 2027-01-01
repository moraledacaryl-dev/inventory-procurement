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

test("recipe costing identifies unresolved evidence and never carries margin across locations",async({page})=>{
  await signIn(page);
  const locations=[{id:"cost-missing",code:"KITCH",name:"Kitchen",is_active:true},{id:"cost-complete",code:"CAFE",name:"Cafe",is_active:true}];
  await page.route(/\/api\/v1\/locations(?:\?|$)/,route=>route.fulfill({json:[locations[1],locations[0]]}));
  const recipe={id:"fictional-costing",code:"TEST-COST",name:"Fictional recipe",output_item_id:"output",output_sku:"OUTPUT",output_name:"Fictional output",yield_quantity:"2",version:1,status:"approved",notes:null,requires_owner_approval:false,created_by_user_id:"fictional-owner",approved_by_user_id:"fictional-reviewer",created_at:"2026-01-01T00:00:00Z",approved_at:"2026-01-01T00:00:00Z"};
  const item={id:"line1",ingredient_item_id:"flour",sku:"FLOUR",item_name:"Fictional flour",base_quantity:"1",waste_factor:"0",effective_quantity:"1",optional:false,available_quantity:"10",unit_cost:"20",line_cost:"20",identity_cost_unverified:false,cost_share_percent:"100"};
  const component={...item,id:"line2",ingredient_item_id:"sauce",sku:"SAUCE",item_name:"Fictional sauce"};
  const third={...item,id:"line3",ingredient_item_id:"utility",sku:"UTILITY",item_name:"Fictional utility"};
  const input=(item_id:string,cost_source:string,upstream:object|null=null)=>({item_id,cost_source,upstream,name:item_id,quantity:"1",material_kind:"purchased",track_stock:true});
  const tree=(missing:boolean)=>({recipe_id:recipe.id,code:recipe.code,version:1,formulation_role:"control",yield_quantity:"2",cost_per_output_unit:missing?"10":"30",missing_cost_lines:missing?3:0,release_blockers:[],inputs:missing?[input("flour","unknown"),input("sauce","selected_recipe_estimate",{recipe_id:"component",missing_cost_lines:1,inputs:[]}),input("utility","utility_cost_not_allocated")]:[input("flour","standard"),input("sauce","weighted_average"),input("utility","standard")],where_used:[],allergens:{contains:[],may_contain:[],unverified_item_ids:[],verified_complete:true}});
  const missingAt=(url:string)=>new URL(url).searchParams.get("location_id")==="cost-missing";
  await page.route(/\/api\/v1\/recipes\/fictional-costing\/costing-detail\?/,route=>{
    const missing=missingAt(route.request().url());
    return route.fulfill({json:{recipe,location:locations[missing?0:1],summary:{ingredient_count:3,total_batch_cost:missing?"20":"60",cost_per_output_unit:missing?"10":"30",available_output_quantity:"10",missing_cost_lines:missing?3:0,unverified_identity_cost_lines:0,constrained_lines:0},lines:missing?[{...item,unit_cost:"0",line_cost:"0"},component,{...third,unit_cost:"0",line_cost:"0"}]:[item,component,third],dependencies:tree(missing)}});
  });
  await page.route(/\/api\/v1\/recipes\/fictional-costing\/dependencies\?/,route=>route.fulfill({json:tree(missingAt(route.request().url()))}));
  let marginCalls=0;
  await page.route(/\/api\/v1\/recipes\/fictional-costing\/margin-scenario$/,route=>{marginCalls++;return route.fulfill({json:{selling_price:"100",cost_per_output_unit:"30",gross_profit_per_unit:"70",food_cost_percent:"30",gross_margin_percent:"70"}})});
  await page.goto("/production/recipes/fictional-costing?location_id=cost-missing");
  const review=page.getByRole("region",{name:"Cost review needed"});
  await expect(review).toBeVisible();
  await expect(review.getByRole("link",{name:"FLOUR — Fictional flour"})).toHaveAttribute("href","/items/flour");
  const componentLink=review.getByRole("link",{name:"Review component costs"});
  await expect(componentLink).toHaveAttribute("href","/production/recipes/component?location_id=cost-missing");
  await expect(review.getByText("Utility allocation not recorded",{exact:false})).toBeVisible();
  await expect(page.locator(".recipe-metrics").getByText("Not verified",{exact:true})).toHaveCount(2);
  await page.getByPlaceholder("Selling price").fill("100");
  await expect(page.getByRole("button",{name:"Calculate margin"})).toBeDisabled();
  expect(marginCalls).toBe(0);
  for(const viewport of [{width:1536,height:864},{width:810,height:1080},{width:390,height:844}]){
    await page.setViewportSize(viewport);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth)).toBeLessThanOrEqual(2);
  }
  await page.getByLabel("Costing location").selectOption("cost-complete");
  await expect(review).not.toBeVisible();
  await page.getByRole("button",{name:"Calculate margin"}).click();
  await expect(page.locator(".margin-results")).toBeVisible();
  expect(marginCalls).toBe(1);
  await page.getByLabel("Costing location").selectOption("cost-missing");
  await expect(review).toBeVisible();
  await expect(page.locator(".margin-results")).not.toBeVisible();
  await expect(page.getByRole("button",{name:"Calculate margin"})).toBeDisabled();
  await page.setViewportSize({width:820,height:1024});
  await page.route(/\/recipes\/component\/costing-detail\?/,route=>{
    const missing=missingAt(route.request().url());
    return route.fulfill({json:{recipe:{...recipe,id:"component",code:"TEST-SAUCE",name:"Fictional sauce"},
      location:locations[missing?0:1],summary:{ingredient_count:1,total_batch_cost:"20",cost_per_output_unit:"10",
        available_output_quantity:"10",missing_cost_lines:missing?1:0,constrained_lines:0},
      lines:[{...item,identity_cost_unverified:missing}]}});
  });
  await page.route(/\/recipes\/component\/dependencies\?/,route=>route.fulfill({json:{...tree(false),recipe_id:"component",inputs:[]}}));
  await componentLink.click();
  await expect(page).toHaveURL(/\/production\/recipes\/component\?location_id=cost-missing$/);
  await expect(page.getByLabel("Costing location")).toHaveValue("cost-missing");
  await expect(review).toBeVisible();
});

test("Operations request continuation displays only the original receipt and clears it on account change",async({page})=>{
  await signIn(page);
  const user=await (await page.request.get("/api/v1/auth/me")).json();
  const ref="86abcfaa-f36c-4dd2-8e8b-fd740687e021";
  let switched=false,lookup=0,creates=0;
  await page.route(/\/api\/v1\/staff-stock-requests(?:\/resume-operations)?$/,async route=>{
    const request=route.request();
    if(!request.url().endsWith("/resume-operations")){
      if(request.method()==="POST")creates++;
      return route.fulfill({status:403,json:{detail:"Unexpected request creation"}});
    }
    lookup++;
    expect(request.headers()["x-inventory-request-actor"]).toBe(user.id);
    expect(request.postDataJSON()).toEqual({client_reference:ref});
    return route.fulfill(switched?{status:409,json:{detail:"Your signed-in account changed."}}:{json:{
      id:"fictional-original",reference:"PR-OP-fictional-original",status:"submitted",location_name:"Reception store",note:"Low stock",lines:[{item_id:"fictional-pen",item_name:"Pen",quantity:"2",unit:"PC"}]
    }});
  });
  await page.goto("/stock-requests/resume?ref="+ref);
  await expect(page.getByText("PR-OP-fictional-original",{exact:true})).toBeVisible();
  await expect(page.getByText("Pen × 2 PC")).toBeVisible();
  await expect(page.getByRole("button",{name:"Send request"})).toHaveCount(0);
  switched=true;
  await page.getByRole("button",{name:"Check again"}).click();
  await expect(page.getByRole("region",{name:"Original request"}).getByRole("alert")).toContainText("Your signed-in account changed");
  await expect(page.getByText("PR-OP-fictional-original",{exact:true})).toHaveCount(0);
  expect(lookup).toBeGreaterThanOrEqual(2);
  expect(creates).toBe(0);
});
