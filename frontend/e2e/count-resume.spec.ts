import { test, expect } from "@playwright/test";

test.use({viewport:{width:820,height:1024},hasTouch:true,serviceWorkers:"block",video:"off"});

test("resume a filtered tablet count at the first uncounted item without saving",async({page,context,baseURL})=>{
  if(!baseURL||!["127.0.0.1","localhost"].includes(new URL(baseURL).hostname))throw new Error("Synthetic loopback app required");
  await context.addCookies([{name:"inventory_session",value:"synthetic-fixture",url:baseURL}]);
  const countId="scroll-test", location={id:"fixture-shelf",code:"S1",name:"Fictional shelf",is_active:true};
  const baseItems=Array.from({length:80},(_,i)=>({id:"item-"+i,item_id:"item-"+i,sku:"SKU-"+i,item_name:"Fictional "+i,base_unit_code:"PC",unit_choices:[],barcodes:[],lots:[],system_quantity:null,snapshot_quantity:null,live_quantity:null,counted_quantity:null,variance_quantity:null,live_drift_quantity:null,note:null}));
  const lines=baseItems.map((item,i)=>({...item,counted_quantity:i===75?null:i===0?"0":"2"}));
  const detail={id:countId,count_number:"COUNT-SCROLL",location_id:location.id,location_code:location.code,location_name:location.name,status:"open",notes:null,blind_count:true,approval_threshold:"0",created_by_user_id:"fixture-counter",approved_by_user_id:null,approved_at:null,created_at:"2026-12-01T08:00:00Z",posted_document_id:null,progress:{total_lines:lines.length,counted_lines:79,remaining_lines:1,completion_percent:98.75,variance_lines:null,absolute_variance:null,estimated_value_variance:null,live_drift_lines:null},exceptions:[],lines};
  const writes:string[]=[];
  await page.route("**/api/v1/**",async route=>{
    const path=new URL(route.request().url()).pathname.replace("/api/v1","");
    if(route.request().method()!=="GET"){writes.push(path);return route.fulfill({status:405,json:{detail:"No writes in this fixture"}});}
    if(path==="/auth/me")return route.fulfill({json:{id:"fixture-counter",full_name:"Fictional counter",email:"counter@example.invalid",role:"counter",offline_valid_until:Math.floor(Date.now()/1000)+3600,permissions:["counts.read","counts.create","counts.submit","recipes.read"],accessible_modules:["counts","recipes"]}});
    if(path==="/counts/"+countId+"/detail")return route.fulfill({json:detail});
    if(path==="/counts/ingredient-checklist")return route.fulfill({json:{version:"fixture",sha256:"fixture",total:0,counts:{},rows:[]}});
    if(path==="/counts/locations")return route.fulfill({json:[location]});
    if(path==="/counts/workspace")return route.fulfill({json:{rows:[detail],pagination:{page:1,page_size:20,total:1,has_previous:false,has_next:false}}});
    if(path==="/ready")return route.fulfill({json:{status:"ready",database:"ok"}});
    return route.fulfill({json:[]});
  });
  await page.goto("/counts");
  await page.getByRole("link",{name:/Continue counting.*COUNT-SCROLL/}).tap({timeout:12000});
  const blank=page.locator("#count-entry-item-75");
  await expect(blank).toHaveValue("",{timeout:15000});
  await expect(page.getByRole("button",{name:"Save & next"})).toBeDisabled();
  const resume=page.getByRole("button",{name:"Go to first uncounted item"});
  await resume.tap();
  await expect(blank).toBeFocused();
  await expect(blank).toBeInViewport({ratio:1});
  await expect(page.getByRole("button",{name:"Save & next"})).toBeDisabled();

  const search=page.getByLabel("Find an item, SKU or barcode");
  await search.fill("SKU-12");
  const edited=page.locator("#count-entry-item-12");
  await edited.fill("7");
  await expect(blank).toHaveCount(0);
  await expect(resume).toBeVisible();
  await resume.tap();
  await expect(search).toHaveValue("");
  await expect(blank).toBeFocused();
  await expect(blank).toBeInViewport({ratio:1});
  await expect.poll(()=>blank.evaluate(el=>{const r=el.getBoundingClientRect();return document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)===el})).toBe(true);
  await expect(edited).toHaveValue("7");
  await expect(page.locator("#count-entry-item-0")).toHaveValue("0");
  await blank.fill("0");
  await expect(resume).toHaveCount(0);
  expect(writes).toEqual([]);
});
