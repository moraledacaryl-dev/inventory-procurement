import { expect, test } from "@playwright/test";

test.use({ video: "off" });

test("room supplies recovers ineligible selections, conflicting revisions and accepted save readback outages", async ({page,context,baseURL})=>{
 if(!baseURL||!["127.0.0.1","localhost"].includes(new URL(baseURL).hostname))throw new Error("Room supplies fixture requires loopback app");
 await context.addCookies([{name:"inventory_session",value:"synthetic-fixture",url:baseURL}]);
 const eligible={id:"soap",name:"Fictional guest soap",location_id:"hk",unit:"PC"};
 let config={revision:3,enabled:true,location_id:"hk",item_ids:["soap","retired-item"],locations:[{id:"hk",name:"Fictional housekeeping store"}],eligible_items:[eligible]};
 let mode:"initial-outage"|"conflict"|"accepted-readback-outage"|"normal"="initial-outage";
 const writes:unknown[]=[];
 await page.route("**/api/v1/**",async route=>{
  const request=route.request(),path=new URL(request.url()).pathname.replace("/api/v1","");
  const reply=(json:unknown,status=200)=>route.fulfill({json,status});
  if(path==="/auth/me")return reply({id:"fictional-owner",email:"fictional@example.invalid",full_name:"Fictional Owner",role:"owner",permissions:["*"],accessible_modules:["items","dashboard","users"],offline_valid_until:Math.floor(Date.now()/1000)+3600});
  if(path==="/room-usage-configuration"){
   if(request.method()==="GET")return mode==="initial-outage"||mode==="accepted-readback-outage"?reply({detail:"Fictional read outage"},503):reply(config);
   if(request.method()==="PUT"){
    const payload=request.postDataJSON();writes.push(payload);
    if(mode==="conflict"){config={...config,revision:4,item_ids:["soap"]};return reply({detail:"Configuration changed; refresh before saving"},409);}
    expect(payload.expected_revision).toBe(config.revision);
    config={...config,revision:config.revision+1,item_ids:payload.item_ids,location_id:payload.location_id,enabled:payload.enabled};
    mode="accepted-readback-outage";
    return reply({revision:config.revision,item_ids:config.item_ids,location_id:config.location_id,enabled:config.enabled});
   }
  }
  if(request.method()!=="GET")throw new Error(`Unexpected fixture write ${path}`);
  return reply([]);
 });
 await page.goto("/settings/room-usage");
 await expect(page.getByText("Room supplies unavailable")).toBeVisible();
 mode="conflict";
 const reload=page.getByRole("button",{name:"Reload saved settings"});
 await reload.click();
 await expect(page.getByText("1 saved item is no longer eligible")).toBeVisible();
 const soap=page.getByRole("checkbox",{name:/Fictional guest soap/});
 const confirm=page.getByRole("checkbox",{name:/I checked the store/});
 const save=page.getByRole("button",{name:"Save room supplies settings"});
 await expect(soap).toBeChecked();await expect(confirm).toBeDisabled();await expect(save).toBeDisabled();
 await page.getByRole("button",{name:"Remove unavailable selections"}).click();
 await expect(soap).toBeChecked();await confirm.check();await save.click();
 await expect(page.getByText("Settings changed elsewhere")).toBeVisible();await expect(save).toBeDisabled();
 expect(writes).toEqual([{expected_revision:3,enabled:true,location_id:"hk",item_ids:["soap"],physical_location_and_consumables_verified:true}]);
 mode="normal";await reload.click();await expect(page.getByText(/List 4/)).toBeVisible();await expect(confirm).not.toBeChecked();
 await confirm.check();await save.click();
 await expect(page.getByText("Save accepted; reload required")).toBeVisible();await expect(save).toBeDisabled();
 expect(writes).toHaveLength(2);expect(writes[1]).toMatchObject({expected_revision:4,item_ids:["soap"]});
 mode="normal";await reload.click();await expect(page.getByText(/List 5/)).toBeVisible();await expect(confirm).not.toBeChecked();
 await expect(save).toBeDisabled();expect(writes).toHaveLength(2);
 for(const width of [1536,810,390]){
  await page.setViewportSize({width,height:900});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth)).toBeLessThanOrEqual(2);
 }
});

test("room supplies settings remain owner-only without loading configuration for another role",async({page,context,baseURL})=>{
 if(!baseURL||!["127.0.0.1","localhost"].includes(new URL(baseURL).hostname))throw new Error("Room supplies fixture requires loopback app");
 await context.addCookies([{name:"inventory_session",value:"synthetic-fixture",url:baseURL}]);
 let configurationRequests=0;
 await page.route("**/api/v1/**",async route=>{
  const path=new URL(route.request().url()).pathname.replace("/api/v1","");
  if(path==="/auth/me")return route.fulfill({json:{id:"fictional-manager",email:"fictional@example.invalid",full_name:"Fictional Manager",role:"manager",permissions:["items.read"],accessible_modules:["items","dashboard"],offline_valid_until:Math.floor(Date.now()/1000)+3600}});
  if(path==="/room-usage-configuration")configurationRequests++;
  return route.fulfill({json:[]});
 });
 await page.goto("/settings/room-usage");
 await expect(page.getByText("Only the owner can set up room supplies.")).toBeVisible();
 await expect(page.getByRole("button",{name:"Save room supplies settings"})).toHaveCount(0);
 expect(configurationRequests).toBe(0);
});
