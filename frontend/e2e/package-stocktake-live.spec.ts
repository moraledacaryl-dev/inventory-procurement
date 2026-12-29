import { passwordFor, finishTemporaryPassword } from "./helpers/temporaryPassword";
import { randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const owner = process.env.E2E_OWNER_EMAIL;
const ownerPassword = process.env.E2E_OWNER_PASSWORD;
test.skip(!owner || !ownerPassword, "Synthetic acceptance database required");
test.use({extraHTTPHeaders: {"X-Requested-With":"HiddenOasisInventory"}});

async function signIn(page:Page,email:string,password:string,landing:RegExp) {
  await page.context().clearCookies();
  await page.goto("/login");
  await page.getByLabel("Email address").fill(email);
  await page.locator('input[name="password"]').fill(passwordFor(email,password));
  await page.getByRole("button",{name:"Sign in"}).click();
  await finishTemporaryPassword(page,email,password);
  await expect(page).toHaveURL(landing);
}
test("assigned counter counts liquid without density and reuses owner-verified setup without posting",async({page},info)=>{
  test.setTimeout(120000);
  const key=randomUUID().slice(0,8);
  const countEmail=`package-counter-${key}@example.com`, secret=randomUUID()+randomUUID();
  await signIn(page,owner!,ownerPassword!,/\/dashboard$/);
  async function post(path:string,data:object) {
    const response=await page.request.post(`/api/v1${path}`,{data});
    expect(response.ok(),await response.text()).toBeTruthy();
    return response.json();
  }
  const location=await post("/locations",{code:`PKG-${key}`,name:`Synthetic cream shelf ${key}`});
  const units=await (await page.request.get("/api/v1/units")).json();
  const unit=units.find((u:{code:string})=>u.code.toUpperCase()==="ML")??await post("/units",{code:"ML",name:"Milliliter",precision:4});
  const categories=await(await page.request.get("/api/v1/categories")).json();
  const name=`All-purpose cream (test ${key})`;
  const item=await post("/items",{name,sku:`CREAM-${key}`,category_id:categories[0].id,base_unit_id:unit.id,standard_cost:"0.1"});
  await post("/stock/receipts",{location_id:location.id,idempotency_key:`package-receipt-${key}`,lines:[{item_id:item.id,quantity:"1000",unit_cost:"0.1"}]});
  await post("/users",{email:countEmail,full_name:"Synthetic package counter",password:secret,role:"counter",location_ids:[location.id]});
  await signIn(page,countEmail,secret,/\/counts$/);
  const count=await post("/counts",{location_id:location.id});
  const detail=async()=>await(await page.request.get(`/api/v1/counts/${count.id}/detail`)).json();
  await page.goto(`/counts/${count.id}`);
  const row=page.getByRole("row").filter({hasText:name});
  await page.getByLabel("Find an item, SKU or barcode").fill(item.sku);
  const quantity=row.getByLabel(`Counted quantity for ${name}`,{exact:true});
  await expect(quantity).toBeEnabled();
  await expect(page.getByRole("columnheader",{name:"Snapshot",exact:true})).toHaveCount(0);
  const open=async()=>{const toggle=row.getByRole("button",{name:"Weigh opened packs or containers"});await toggle.click();await expect(toggle).toHaveAttribute("aria-expanded","true");};
  const liquid=row.getByRole("button",{name:"Count sealed liquid packs"});
  await liquid.click();
  await expect(liquid).toHaveAttribute("aria-expanded","true");
  await row.getByLabel("Number of sealed packs").fill("5");
  await row.getByLabel("Printed mL per sealed pack").fill("200");
  await row.getByLabel("Measured open liquid (mL)").fill("100");
  await expect(row.getByText("1100 mL",{exact:true})).toBeVisible();
  const directPng=await row.screenshot();
  if(process.env.COUNT_WEIGHING_EVIDENCE_DIR) {
    await mkdir(process.env.COUNT_WEIGHING_EVIDENCE_DIR,{recursive:true});
    await writeFile(path.join(process.env.COUNT_WEIGHING_EVIDENCE_DIR, info.project.name+"-direct-liquid.png"),directPng);
  }
  await info.attach("Sealed and measured direct volume",{body:directPng,contentType:"image/png"});
  await row.getByRole("button",{name:"Use liquid total"}).click();
  await expect(quantity).toHaveValue(/1100(\.0+)?/);
  await page.getByRole("button",{name:"Save & next",exact:true}).click();
  await expect(page.getByText("Count progress saved",{exact:true})).toBeVisible();
  await open();
  await row.getByRole("button",{name:"Set up a package"}).click();
  await expect(row.getByLabel("Package name")).toBeVisible();
  await row.getByLabel("Package name").fill("Sample 200 mL carton");
  await row.getByLabel("Net amount on label").fill("200");
  await row.getByLabel("Full unopened weight (g)").fill("220");
  await expect(row.getByLabel(/density/i)).toHaveCount(0);
  await expect(row.getByRole("button",{name:"Save setup",exact:true})).toBeDisabled();
  await row.getByRole("link",{name:"report the actual grams for review"}).click();
  await expect(page.getByLabel("Observed unit",{exact:true})).toBeVisible();
  // Ordinary staff cannot create a manual density through a forged API call.
  const forged=await page.request.post(`/api/v1/counts/${count.id}/items/${item.id}/package-profiles`,{data:{package_label:"Test forbidden",full_gross_g:220,label_net_quantity:200,label_net_unit:"ml",density_g_per_ml:"1.05",density_confirmed:true}});
  expect(forged.status()).toBe(403);
  await signIn(page,owner!,ownerPassword!,/\/dashboard$/);
  await page.goto(`/counts/${count.id}`);
  await page.getByLabel("Find an item, SKU or barcode").fill(item.sku);
  await open();
  await row.getByRole("button",{name:"Set up a package"}).click();
  await expect(row.getByLabel("Package name")).toBeVisible();
  await row.getByLabel("Package name").fill("Sample 200 mL carton");
  await row.getByLabel("Net amount on label").fill("200");
  await row.getByLabel("Unit on label").selectOption("ml");
  await row.getByLabel("Full unopened weight (g)").fill("220");
  await row.getByLabel("Verified density (g/mL)").fill("1.05");
  await expect(row.getByRole("button",{name:"Save setup",exact:true})).toBeDisabled();
  await row.getByLabel("I verified this exact product value; it is not a guess.").check();
  await row.getByRole("button",{name:"Save setup",exact:true}).click();
  await expect(row.getByText("Setup saved. Use it again for this item at this location.")).toBeVisible();
  await signIn(page,countEmail,secret,/\/counts$/);
  await page.goto(`/counts/${count.id}`);
  await page.getByLabel("Find an item, SKU or barcode").fill(item.sku);
  await open();
  await row.getByLabel("Choose a matching setup").selectOption({label:"Sample 200 mL carton · 200 mL"});
  await row.getByLabel("Sealed packs").fill("5");
  await row.getByLabel("Opened pack 1 weight (g)").fill("115");
  await expect(row.getByText(/≈ 1,100 mL/)).toBeVisible();
  const png=await row.screenshot();
  if (process.env.COUNT_WEIGHING_EVIDENCE_DIR) {
    await mkdir(process.env.COUNT_WEIGHING_EVIDENCE_DIR,{recursive:true});
    await writeFile(path.join(process.env.COUNT_WEIGHING_EVIDENCE_DIR, info.project.name + "-weighing.png"),png);
  }
  await info.attach("Count scale and total",{body:png,contentType:"image/png"});
  await row.getByRole("button",{name:"Use this total"}).click();
  await expect(quantity).toHaveValue(/1100(\.0+)?/);
  await page.getByRole("button",{name:"Save & next",exact:true}).click();
  await expect(page.getByText("Count progress saved",{exact:true})).toBeVisible();
  expect((await detail()).posted_document_id).toBeNull();
  expect(Number((await detail()).lines.find((x:{item_id:string})=>x.item_id===item.id).counted_quantity)).toBe(1100);
  await page.reload();
  await page.getByLabel("Find an item, SKU or barcode").fill(item.sku);
  await open();
  await expect(row.getByLabel("Choose a matching setup")).toContainText("Sample 200 mL carton");
  expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth + 2)).toBeTruthy();
});

test("count worksheet keeps calculator controls above the sticky save bar",async({page,context,baseURL})=>{
  if(!baseURL||!["127.0.0.1","localhost"].includes(new URL(baseURL).hostname))throw new Error("Synthetic loopback app required");
  await context.addCookies([{name:"inventory_session",value:"synthetic-fixture",url:baseURL}]);
  const countId="scroll-test", location={id:"fixture-shelf",code:"S1",name:"Fictional shelf",is_active:true};
  const baseItems=Array.from({length:12},(_,i)=>({id:"item-"+i,item_id:"item-"+i,sku:"SKU-"+i,item_name:"Fictional "+i,base_unit_code:"PC",unit_choices:[],barcodes:[],lots:[],system_quantity:null,snapshot_quantity:null,live_quantity:null,counted_quantity:null,variance_quantity:null,live_drift_quantity:null,note:null}));
  const target={...baseItems[0],id:"liquid-target",item_id:"liquid-target",sku:"CREAM-FIXTURE",item_name:"Fictional cream",base_unit_code:"ML"};
  const lines=[...baseItems.slice(0,6),target,...baseItems.slice(6)];
  const detail={id:countId,count_number:"COUNT-SCROLL",location_id:location.id,location_code:location.code,location_name:location.name,status:"open",notes:null,blind_count:true,approval_threshold:"0",created_by_user_id:"fixture-counter",approved_by_user_id:null,approved_at:null,created_at:"2026-12-01T08:00:00Z",posted_document_id:null,progress:{total_lines:lines.length,counted_lines:0,remaining_lines:lines.length,completion_percent:0,variance_lines:null,absolute_variance:null,estimated_value_variance:null,live_drift_lines:null},exceptions:[],lines};
  const writes:string[]=[];
  await page.route("**/api/v1/**",async route=>{
    const path=new URL(route.request().url()).pathname.replace("/api/v1","");
    if(route.request().method()!=="GET"){writes.push(path);return route.fulfill({status:405,json:{detail:"No writes in this fixture"}});}
    if(path==="/auth/me")return route.fulfill({json:{id:"fixture-counter",full_name:"Fictional counter",email:"counter@example.invalid",role:"counter",offline_valid_until:Math.floor(Date.now()/1000)+3600,permissions:["counts.read","counts.create","counts.submit","recipes.read"],accessible_modules:["counts","recipes"]}});
    if(path==="/counts/"+countId+"/detail")return route.fulfill({json:detail});
    if(path==="/counts/ingredient-checklist")return route.fulfill({json:{version:"fixture",sha256:"fixture",total:0,counts:{},rows:[]}});
    if(path==="/ready")return route.fulfill({json:{status:"ready",database:"ok"}});
    return route.fulfill({json:[]});
  });
  await page.goto("/counts/"+countId);
  const saveBar=page.locator(".count-save-bar");
  await expect(saveBar).toHaveCSS("position","sticky");
  const scrolling=await page.evaluate(()=>({behavior:getComputedStyle(document.documentElement).scrollBehavior,padding:parseFloat(getComputedStyle(document.documentElement).scrollPaddingBlockEnd)}));
  expect(scrolling.behavior).toBe("auto");
  expect(scrolling.padding).toBeGreaterThan(0);
  const row=page.getByRole("row").filter({hasText:"Fictional cream"});
  const liquid=row.getByRole("button",{name:"Count sealed liquid packs"});
  // Native end alignment must account for the persistent bottom action bar.
  await liquid.evaluate(el=>el.scrollIntoView({block:"end"}));
  expect(await liquid.evaluate(el=>{const r=el.getBoundingClientRect();const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return Boolean(hit&&el.contains(hit))})).toBeTruthy();
  await liquid.click();
  await expect(liquid).toHaveAttribute("aria-expanded","true");
  await expect(row.getByLabel("Number of sealed packs")).toBeVisible();
  const weigh=row.getByRole("button",{name:"Weigh opened packs or containers"});
  await weigh.click();
  await expect(weigh).toHaveAttribute("aria-expanded","true");
  await row.getByRole("button",{name:"Set up a package"}).click();
  await expect(row.getByLabel("Package name")).toBeVisible();
  expect(writes).toEqual([]);
});
