import { expect, test, type Page } from "@playwright/test";

async function workspace(page:Page, owner:boolean) {
  let denied=false;
  const writes:string[]=[];
  const item={id:"mapping",pos_system:"hidden-oasis-pos",external_product_id:"TEST-01",
    recipe_id:"recipe",location_id:"cafe",location_code:"CAF",recipe_status:"approved",
    is_active:true,healthy:false,review:{reason:"missing_cost",sku:"TEST-EXTRA",item_id:"extra",recipe_id:"recipe"}};
  const locations=["other","cafe"].map(id=>({id,name:id,code:id,is_active:true}));
  await page.route("**/api/v1/**",route=>{
    const request=route.request();
    if(request.method()!=="GET")writes.push(request.method());
    const path=new URL(request.url()).pathname.slice("/api/v1".length);
    let json:unknown=[];
    if(path==="/auth/me")json={id:"test",full_name:"Fictional",role:owner?"owner":"viewer",
      accessible_modules:["integrations","production","stock"],permissions:[owner?"*":"*.read"]};
    if(path==="/integrations/pos/workspace"){
      if(denied)return route.fulfill({status:403,json:{detail:"Unavailable"}});
      json={mappings:[item],unmapped_skus:["TEST-02"],events:[],summary:{active_mapping_count:1,
        stale_mapping_count:1,processed_event_count:0,failed_event_count:0}};
    }
    if(path==="/locations")json=locations;
    if(path==="/recipes/item-options")json={ingredients:[],outputs:[]};
    if(path==="/recipes/recipe/costing-detail")json={location:locations[1],recipe:{id:"recipe",code:"TEST",name:"Recipe",status:"approved"},
      lines:[],summary:{missing_cost_lines:1}};
    if(path==="/recipes/recipe/dependencies")json={inputs:[],where_used:[],release_blockers:[],allergens:{verified_complete:false,contains:[],may_contain:[],unverified_item_ids:[]}};
    return route.fulfill({json});
  });
  const origin = new URL("/", test.info().project.use.baseURL!);
  await page.context().addCookies([{name:"inventory_session",value:"fictional",url:origin.href}]);
  await page.goto("/integrations/pos");
  return {writes,deny(){denied=true;}};
}

test("Owner can find the affected SKU, location and existing correction forms",async({page})=>{
  const source=await workspace(page,true);
  const area=page.getByRole("region",{name:"Product mappings"});
  await expect(area.getByText("Missing stock cost · TEST-EXTRA")).toBeVisible();
  await expect(area.getByRole("link",{name:"Ingredient"})).toHaveAttribute("href","/items/extra");
  await expect(area.getByRole("link",{name:"No PO"})).toHaveAttribute("href","/stock#no-po-receipt");
  for(const viewport of [{width:1536,height:864},{width:810,height:1080},{width:390,height:844}]){
    await page.setViewportSize(viewport);
    expect(await area.evaluate(node=>node.scrollWidth-node.clientWidth)).toBeLessThanOrEqual(2);
  }
  await area.getByRole("link",{name:"Recipe costs"}).click();
  await expect(page.getByLabel("Costing location")).toHaveValue("cafe");
  await page.goto("/integrations/pos");
  await area.getByText(/published SKUs/).click();
  await area.getByRole("link",{name:"Open product mapping"}).click();
  await expect(page.getByPlaceholder("Actual POS product SKU")).toBeVisible();
  await page.goto("/integrations/pos");
  await expect(area.getByText("TEST-01")).toBeVisible();
  source.deny();
  await area.getByRole("button",{name:"Refresh mappings"}).click();
  await expect(page.getByText("POS workspace unavailable")).toBeVisible();
  await expect(area.getByText("TEST-01")).toHaveCount(0);
  expect(source.writes).toEqual([]);
});

test("Read-only users have no mapping controls or owner correction links",async({page})=>{
  await workspace(page,false);
  await expect(page.getByText("TEST-01")).toBeVisible();
  await expect(page.getByText(/TEST-EXTRA|published SKUs|Recipe costs/)).toHaveCount(0);
  await expect(page.getByRole("button",{name:"Deactivate"})).toHaveCount(0);
});
