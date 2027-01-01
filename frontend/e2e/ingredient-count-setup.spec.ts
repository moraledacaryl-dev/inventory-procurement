import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.use({ video: "off" });
type Measurement = { profile_id: string; gross_g: string };
type Sealed = { profile_id: string; quantity: number };
type MeasurementBody = { package_measurements?: Measurement[]; sealed_packages?: Sealed[]; direct_quantity?: string };
type Entry = MeasurementBody & { item_id: string; counted_quantity?: string|null };
type CapturedBody = { lines?: Entry[] } & MeasurementBody;

test("counter opens a blind count, enters pieces, sets up two weigh methods, and reuses setup", async ({ page, context, baseURL }, info) => {
  if(!baseURL || !["127.0.0.1","localhost"].includes(new URL(baseURL).hostname)) throw new Error("The mock count test requires a local loopback app.");
  await context.addCookies([{name:"inventory_session",value:"synthetic-fixture",url:baseURL}]);
  test.setTimeout(120000);
  const counts = "/counts/synthetic-01";
  const location = { id: "fixture-location", code: "F01", name: "Synthetic counting shelf", is_active: true };
  const quantities = new Map<string,string>();
  const profiles = new Map<string, Record<string,unknown>[]>();
  const writes: { path: string; body: CapturedBody | "unexpected" }[] = [];
  let logoutRequests=0, logoutSucceeds=false, expireOnSave=false;
  const progress = () => ({ total_lines:fixtureRows.length, counted_lines:quantities.size, remaining_lines:fixtureRows.length-quantities.size,
    completion_percent:Math.round(100*quantities.size/fixtureRows.length), variance_lines:null, absolute_variance:null,
    estimated_value_variance:null, live_drift_lines:null });
  const header = { id:"synthetic-01", count_number:"COUNT-TEST", location_id:location.id, location_code:location.code,
    location_name:location.name, status:"open", notes:null, blind_count:true, approval_threshold:"0",
    created_by_user_id:"counter1", approved_by_user_id:null, approved_at:null, created_at:"2026-12-01T08:00:00Z", posted_document_id:null };
  const fixtureRows = [["eggs","Synthetic eggs","PC"],["flour","Synthetic flour","G"],["sauce","Synthetic sauce","G"],["long","Long synthetic product name with batch, package and shelf description that must wrap on narrow tablets","container-equivalent-unavailable"]];
  const detail = () => ({...header, rendered_actor_id:"counter1", progress:progress(), exceptions:[], lines:fixtureRows.map(([id,name,unit])=>
    ({id,item_id:id,sku:id.toUpperCase(),item_name:name,base_unit_code:unit,unit_choices:[],barcodes:[],lots:[],
      system_quantity:null,snapshot_quantity:null,live_quantity:null,counted_quantity:quantities.get(id)??null,
      variance_quantity:null,live_drift_quantity:null,note:null}))});
  function result(item:string, body:MeasurementBody) {
    const rows=profiles.get(item)??[];
    const find=(id:string)=>rows.find(r=>r.id===id);
    let net=0; let sealed=0;
    for(const m of body.package_measurements??[]){
      const p=find(m.profile_id); if(!p) return null;
      const tare=p.empty_tare_g!==null ? Number(p.empty_tare_g) : Number(p.full_gross_g)-Number(p.label_net_quantity);
      if(Number(m.gross_g)<tare) return null;
      net+=Number(m.gross_g)-tare;
    }
    for(const s of body.sealed_packages??[]){
      const p=find(s.profile_id); if(!p) return null;
      sealed+=Number(p.label_net_quantity)*s.quantity;
    }
    return {counted_quantity:String(net+sealed+Number(body.direct_quantity??0)),base_unit_code:"G",net_weight_g:String(net)};
  }
  await page.route("**/api/v1/**", async route=>{
    const url = new URL(route.request().url());
    const path=url.pathname.replace("/api/v1","");
    const method=route.request().method();
    const reply=(json:unknown,status=200)=>route.fulfill({json,status});
    if(method==="GET"){
      if(path==="/auth/me") return reply({id:"counter1",full_name:"Synthetic Counter",email:"counter@example.invalid",role:"counter",offline_valid_until:Math.floor(Date.now()/1000)+3600,permissions:["counts.read","counts.create","counts.submit","recipes.read"],accessible_modules:["counts","recipes"]});
      if(path==="/counts/locations") return reply([location]);
      if(path==="/counts/workspace") return reply({rows:[{...header,progress:progress()}],pagination:{page:1,page_size:25,total:1,has_previous:false,has_next:false}});
      if(path===counts+"/detail") return reply(detail());
      if(path==="/counts/ingredient-checklist") return reply({version:"fixture",sha256:"test",total:0,counts:{},rows:[]});
    }
    const match=path.match(/^\/counts\/synthetic-01\/items\/(flour|sauce)\/(package-profiles|package-preview)$/);
    if(match){
      const [, item, action]=match;
      const current=profiles.get(item)??[];
      if(method==="GET"&&action==="package-profiles") return reply(current);
      if(method==="POST"){
        const body=route.request().postDataJSON(); writes.push({path,body});
        if(action==="package-profiles"){
          const saved={id:item+"-profile",created_at:header.created_at,empty_tare_g:null,full_gross_g:null,
            label_net_quantity:null,label_net_unit:null,label_net_weight_g:null,density_g_per_ml:null,...body};
          profiles.set(item,[...current,saved]); return reply(saved,201);
        }
        const preview=result(item,body);
        return preview ? reply(preview) : reply({detail:"Weight is below the saved tare"},422);
      }
    }
    if(method==="POST"&&path==="/auth/logout"){
      logoutRequests++;
      return logoutSucceeds?route.fulfill({status:204}):reply({detail:"Synthetic logout outage"},503);
    }
    if(method==="PUT"&&path===counts+"/entries"){
      expect(route.request().headers()["x-inventory-count-actor"]).toBe("counter1");
      if(expireOnSave)return reply({detail:"Synthetic expired session"},401);
      const body=route.request().postDataJSON(); writes.push({path,body});
      for(const line of body.lines) {
        const next=line.package_measurements ? result(line.item_id,line)?.counted_quantity : line.counted_quantity;
        if(next===undefined||next===null) quantities.delete(line.item_id); else quantities.set(line.item_id,String(next));
      }
      return reply(detail());
    }
    if(method!=="GET") writes.push({path,body:"unexpected"});
    return reply({detail:"Isolated fixture: no route for "+path},404);
  });
  const capture=async(label:string)=>{
    const path=info.outputPath(label+".png");
    await page.screenshot({path,fullPage:true,animations:"disabled"});
    await info.attach(label,{path,contentType:"image/png"});
  };
  const noOverflow=async()=>{
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth)).toBeLessThanOrEqual(2);
  };
  await page.goto("/counts");
  await page.getByRole("link",{name:"Continue counting · COUNT-TEST"}).click();
  await expect(page).toHaveURL(/\/counts\/synthetic-01$/);
  for(const heading of ["Snapshot","Live","Variance"]) await expect(page.getByRole("columnheader",{name:heading,exact:true})).toHaveCount(0);
  await expect(page.getByRole("button",{name:"Approve and post",exact:true})).toHaveCount(0);
  const row=(item:string)=>page.getByRole("row").filter({hasText:"Synthetic "+item});
  const weigh=(item:string)=>row(item).getByRole("button",{name:"Weigh opened packs or containers"});
  const quantity=(item:string)=>page.getByLabel("Counted quantity for Synthetic "+item,{exact:true});
  await expect(weigh("eggs")).toHaveCount(0);
  await expect(row("eggs")).toContainText(/Pieces/i); await expect(row("flour")).toContainText(/Grams/i);
  await expect(quantity("eggs")).toHaveValue("");
  await expect(page.getByRole("button",{name:"Save & next",exact:true})).toBeDisabled();
  await quantity("eggs").fill("0");
  page.once("dialog",dialog=>dialog.dismiss());
  await page.getByRole("link",{name:/Count sessions/}).click();
  await expect(page).toHaveURL(/\/counts\/synthetic-01$/);
  await expect(quantity("eggs")).toHaveValue("0");
  await expect(page.getByRole("button",{name:"Submit saved count"})).toBeDisabled();
  expect(writes).toHaveLength(0);
  await page.getByRole("button",{name:"Save & next",exact:true}).click();
  await expect(page.getByText("Count progress saved",{exact:true})).toBeVisible();
  await expect(quantity("eggs")).toHaveValue("0");
  await expect(quantity("flour")).toBeFocused();
  await quantity("eggs").fill("6"); await weigh("flour").click();
  let panel=page.getByRole("region",{name:"Count packs or containers for Synthetic flour"});
  await panel.getByRole("button",{name:"Set up a package",exact:true}).click();
  await panel.getByLabel("Package name",{exact:true}).fill("Flour bag 1 kg");
  await panel.getByLabel("Net amount on label",{exact:true}).fill("1000");
  await panel.getByLabel(/^Unit on label/).selectOption("g");
  await panel.getByLabel("Full unopened weight (g)",{exact:true}).fill("1060");
  await noOverflow(); await capture("first-package-setup");
  const axe = await new AxeBuilder({page}).include("[aria-label='Count packs or containers for Synthetic flour']").withTags(["wcag2a","wcag2aa","wcag21a","wcag21aa"]).analyze();
  expect(axe.violations.filter(v=>v.impact==="serious"||v.impact==="critical").map(v=>v.id)).toEqual([]);
  await panel.getByRole("button",{name:"Save setup",exact:true}).click();
  await panel.getByLabel("Sealed packs",{exact:true}).fill("1");
  await panel.getByLabel("Opened pack 1 weight (g)",{exact:true}).fill("10");
  await expect(panel.getByRole("alert")).toContainText("below the saved tare");
  await expect(panel.getByRole("button",{name:"Use this total",exact:true})).toBeDisabled();
  await panel.getByLabel("Opened pack 1 weight (g)",{exact:true}).fill("310");
  await expect(panel.getByText(/1,250 g/)).toBeVisible();
  await noOverflow(); await capture("opened-plus-sealed-total");
  await panel.getByRole("button",{name:"Use this total",exact:true}).click();
  await expect(quantity("flour")).toHaveValue("1250");
  await weigh("sauce").click();
  panel=page.getByRole("region",{name:"Count packs or containers for Synthetic sauce"});
  await panel.getByRole("button",{name:"Set up an empty container",exact:true}).click();
  await panel.getByLabel("Container name",{exact:true}).fill("Matching blue tub + lid");
  await panel.getByLabel("Empty container weight (g)",{exact:true}).fill("125");
  await panel.getByRole("button",{name:"Save setup",exact:true}).click();
  await panel.getByLabel("Container with contents (g)",{exact:true}).fill("425");
  await expect(panel.getByText(/300 g/)).toBeVisible();
  await noOverflow(); await capture("tub-total");
  await panel.getByRole("button",{name:"Use this total",exact:true}).click();
  await page.getByRole("button",{name:"Save & next",exact:true}).click();
  await expect(page.getByText("Count progress saved",{exact:true})).toBeVisible();
  const entries=writes.flatMap(w=>w.path.endsWith("/entries") && w.body!=="unexpected" ? w.body.lines??[] : []).filter(line=>line.counted_quantity!=="0");
  expect(entries).toEqual(expect.arrayContaining([
    expect.objectContaining({item_id:"eggs",counted_quantity:"6"}),
    expect.objectContaining({item_id:"flour",package_measurements:[{profile_id:"flour-profile",gross_g:"310"}],sealed_packages:[{profile_id:"flour-profile",quantity:1}]}),
    expect.objectContaining({item_id:"sauce",package_measurements:[{profile_id:"sauce-profile",gross_g:"425"}]}),
  ]));
  expect(writes.some(w=>w.path.endsWith("/entries")&&w.body!=="unexpected"&&w.body.lines?.some(line=>line.item_id==="eggs"&&line.counted_quantity==="0"))).toBe(true);
  for(const line of entries.filter(line=>line.item_id!=="eggs")) expect(line.counted_quantity).toBeUndefined();
  await page.reload();
  await expect(quantity("eggs")).toHaveValue("6");
  await expect(quantity("flour")).toHaveValue("1250");
  await expect(quantity("sauce")).toHaveValue("300");
  await weigh("flour").click();
  panel=page.getByRole("region",{name:"Count packs or containers for Synthetic flour"});
  await panel.getByLabel(/^Choose a matching setup/).selectOption("flour-profile");
  await expect(panel.getByLabel("Opened pack 1 weight (g)",{exact:true})).toBeVisible();
  if (info.project.name === "desktop-chromium") {
    const longEntry=page.getByLabel(/^Counted quantity for Long synthetic product/);
    await longEntry.fill("999999999.9999");
    for(const viewport of [{width:1536,height:864},{width:1024,height:768},{width:810,height:1080},{width:390,height:844}]){
      await page.setViewportSize(viewport);
      await noOverflow();
      await expect(longEntry).toHaveValue("999999999.9999");
      await expect(page.getByRole("button",{name:"Save & next",exact:true})).toBeEnabled();
    }
    await capture("count-long-label-mobile");
    await longEntry.fill("");
  }
  expect(writes.filter(w=>w.path.endsWith("/package-profiles"))).toHaveLength(2);
  expect(writes.some(w=>w.body==="unexpected")).toBe(false);
  if(info.project.name==="desktop-chromium"){
    const longEntry=page.getByLabel(/^Counted quantity for Long synthetic product/);
    await expect(longEntry).toHaveValue("");
    await longEntry.fill("4");
    const dialogs:string[]=[];
    let accept=false;
    const handler=(dialog:import("@playwright/test").Dialog)=>{dialogs.push(dialog.type());return accept?dialog.accept():dialog.dismiss()};
    page.on("dialog",handler);
    await page.getByRole("button",{name:"Account menu for Synthetic Counter"}).click();
    const signOut=page.getByRole("menuitem",{name:"Sign out"});
    await signOut.click();
    expect(logoutRequests).toBe(0);
    await expect(longEntry).toHaveValue("4");
    accept=true;
    await signOut.click();
    await expect.poll(()=>logoutRequests).toBe(1);
    await expect(signOut).toBeEnabled();
    await expect(longEntry).toHaveValue("4");
    accept=false;
    await page.keyboard.press("Escape");
    await expect(signOut).toHaveCount(0);
    await page.getByRole("link",{name:/Count sessions/}).click();
    await expect(page).toHaveURL(/\/counts\/synthetic-01$/);
    await expect(longEntry).toHaveValue("4");
    accept=true;logoutSucceeds=true;
    if(!await signOut.isVisible())await page.getByRole("button",{name:"Account menu for Synthetic Counter"}).click();
    await signOut.click();
    await expect(page).toHaveURL(/\/login\?signed_out=1$/);
    expect(logoutRequests).toBe(2);
    expect(dialogs).toEqual(["confirm","confirm","confirm","confirm"]);
    // No unsaved draft is recovered across sign-out. A forced 401 redirect also bypasses the editor prompt.
    await page.goto(counts);
    await expect(longEntry).toHaveValue("");
    await longEntry.fill("5");
    expireOnSave=true;
    const before=dialogs.length;
    await page.getByRole("button",{name:"Save & next",exact:true}).click();
    await expect(page).toHaveURL(/\/login\?expired=1&next=/);
    expect(dialogs.length).toBe(before);
    page.off("dialog",handler);
  }
});
