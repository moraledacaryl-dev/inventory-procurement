import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.use({ video: "off" });
type Measurement = { profile_id: string; gross_g: string };
type Sealed = { profile_id: string; quantity: number };
type MeasurementBody = { package_measurements?: Measurement[]; sealed_packages?: Sealed[]; direct_quantity?: string };
type Entry = MeasurementBody & { item_id: string; counted_quantity?: string|null; note?: string|null };
type CapturedBody = { lines?: Entry[] } & MeasurementBody;

test("counter opens a blind count, enters pieces, sets up two weigh methods, and reuses setup", async ({ page, context, baseURL }, info) => {
  if(!baseURL || !["127.0.0.1","localhost"].includes(new URL(baseURL).hostname)) throw new Error("The mock count test requires a local loopback app.");
  await context.addCookies([{name:"inventory_session",value:"synthetic-fixture",url:baseURL}]);
  test.setTimeout(90000);
  const counts = "/counts/synthetic-01";
  const location = { id: "fixture-location", code: "F01", name: "Synthetic counting shelf", is_active: true };
  const quantities = new Map<string,string>();
  const notes = new Map<string,string>();
  const profiles = new Map<string, Record<string,unknown>[]>();
  const writes: { path: string; body: CapturedBody | "unexpected" }[] = [];
  const progress = () => ({ total_lines:3, counted_lines:quantities.size, remaining_lines:3-quantities.size,
    completion_percent:Math.round(100*quantities.size/3), variance_lines:null, absolute_variance:null,
    estimated_value_variance:null, live_drift_lines:null });
  const header = { id:"synthetic-01", count_number:"COUNT-TEST", location_id:location.id, location_code:location.code,
    location_name:location.name, status:"open", notes:null, blind_count:true, approval_threshold:"0",
    created_by_user_id:"counter1", approved_by_user_id:null, approved_at:null, created_at:"2026-12-01T08:00:00Z", posted_document_id:null };
  const fixtureRows = [["eggs","Synthetic eggs","PC"],["flour","Synthetic flour","G"],["sauce","Synthetic sauce","G"]];
  const detail = () => ({...header, progress:progress(), exceptions:[], lines:fixtureRows.map(([id,name,unit])=>
    ({id,item_id:id,sku:id.toUpperCase(),item_name:name,base_unit_code:unit,unit_choices:[],barcodes:[id==="flour"?"1000102":id==="eggs"?"2000101":"2000103"],lots:[],
      system_quantity:null,snapshot_quantity:null,live_quantity:null,counted_quantity:quantities.get(id)??null,
      variance_quantity:null,live_drift_quantity:null,note:notes.get(id)??null}))});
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
      if(path==="/ready") return reply({status:"ready",database:"ok"});
      if(path==="/auth/me") return reply({id:"counter1",full_name:"Synthetic Counter",email:"counter@example.invalid",role:"counter",permissions:["counts.read","counts.create","counts.submit","recipes.read"],accessible_modules:["counts","recipes"]});
      if(path==="/counts/locations") return reply([location]);
      if(path==="/counts/workspace") return reply({rows:[
        {...header,id:"recent-reviewed",status:"approved",count_number:"COUNT-REVIEWED",location_name:"Demo review shelf",progress:progress()},
        {...header,progress:progress()},
      ],pagination:{page:1,page_size:25,total:2,has_previous:false,has_next:false}});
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
    if(method==="PUT"&&path===counts+"/entries"){
      const body=route.request().postDataJSON(); writes.push({path,body});
      for(const line of body.lines) {
        const next=line.package_measurements ? result(line.item_id,line)?.counted_quantity : line.counted_quantity;
        if(next===undefined||next===null) quantities.delete(line.item_id); else quantities.set(line.item_id,String(next));
        if(line.note === null) notes.delete(line.item_id);
        else if (line.note !== undefined) notes.set(line.item_id,line.note);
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
  const tabletLayout = info.project.name === "ipad-webkit" || process.env.COUNTS_TABLET_CHECK === "1";
  if (tabletLayout) await page.setViewportSize({width:744,height:1133});
  await page.goto("/counts");
  const continueCount = page.getByRole("link",{name:"Continue counting · COUNT-TEST"});
  const firstCard=page.getByRole("list",{name:"Active count sessions"}).getByRole("listitem").first();
  await expect(firstCard).toContainText("Synthetic counting shelf");
  if (tabletLayout) {
    await expect(continueCount).toBeInViewport();
    const path=info.outputPath("ipad-mini-count-list.png");
    await page.screenshot({path,animations:"disabled",scale:"css"});
    await info.attach("ipad-mini-count-list",{path,contentType:"image/png"});
  }
  await continueCount.click();
  await expect(page).toHaveURL(/\/counts\/synthetic-01$/);
  for(const heading of ["Snapshot","Live","Variance"]) await expect(page.getByRole("columnheader",{name:heading,exact:true})).toHaveCount(0);
  await expect(page.getByRole("button",{name:"Approve and post",exact:true})).toHaveCount(0);
  const row=(item:string)=>page.getByRole("row").filter({hasText:"Synthetic "+item});
  const weigh=(item:string)=>row(item).getByRole("button",{name:"Weigh opened packs or containers"});
  const quantity=(item:string)=>page.getByLabel("Counted quantity for Synthetic "+item,{exact:true});
  await expect(weigh("eggs")).toHaveCount(0);
  await expect(row("eggs")).toContainText(/Pieces/i); await expect(row("flour")).toContainText(/Grams/i);
  await expect(quantity("eggs")).toHaveValue("");
  const saveCounts=page.getByRole("button",{name:"Save my counts",exact:true});
  const captureTablet=async(label:string)=>{
    const path=info.outputPath(label+".png");
    await page.screenshot({path,animations:"disabled",scale:"css"});
    await info.attach(label,{path,contentType:"image/png"});
  };
  if (tabletLayout) {
    for(const [label,width,height] of [["portrait",744,1133],["landscape",1133,744]] as const){
      await page.setViewportSize({width,height});
      await expect(quantity("eggs")).toBeInViewport({ratio:1});
      await expect(saveCounts).toBeInViewport({ratio:1});
      await noOverflow();
      await captureTablet("ipad-mini-count-"+label);
    }
    // Landscape does not choose a sidebar mode for the counter.
    const collapseNav = page.getByRole("button",{name:"Collapse navigation",exact:true});
    const expandNav = page.getByRole("button",{name:"Expand navigation",exact:true});
    await expect(collapseNav).toBeVisible();
    await collapseNav.click();
    await expect(expandNav).toBeVisible();
    await page.setViewportSize({width:744,height:1133});
    await page.setViewportSize({width:1133,height:744});
    await expect(expandNav).toBeVisible();
    await expandNav.click();
    await expect(collapseNav).toBeVisible();
    await page.setViewportSize({width:744,height:1133});
  }
  await expect(saveCounts).toBeDisabled();
  await quantity("eggs").fill("0");
  await page.getByRole("button",{name:"Save my counts",exact:true}).click();
  await expect(page.getByText("Count progress saved",{exact:true})).toBeVisible();
  await expect(quantity("eggs")).toHaveValue("0");
  // Enter advances through actual visible rows without saving or submitting.
  const search = page.getByLabel("Find an item, SKU or barcode",{exact:true});
  const submitCount = page.getByRole("button",{name:"Submit saved count",exact:true});
  const writesBeforeKeyboard = writes.length;
  await quantity("eggs").fill("6");
  await expect(quantity("eggs")).toHaveAttribute("enterkeyhint","next");
  await quantity("eggs").press("Enter");
  await expect(quantity("flour")).toBeFocused();
  await row("flour").getByRole("button",{name:"Next item",exact:true}).click();
  await expect(quantity("sauce")).toBeFocused();
  await search.fill("20001");
  await expect(quantity("flour")).toHaveCount(0);
  await expect(quantity("sauce")).toHaveAttribute("enterkeyhint","done");
  await quantity("eggs").press("Enter");
  await expect(quantity("sauce")).toBeFocused();
  await quantity("sauce").press("Enter");
  await expect(quantity("sauce")).toBeFocused();
  expect(writes).toHaveLength(writesBeforeKeyboard);
  await expect(submitCount).toBeDisabled();
  await search.clear();

  // Hiding a note is a display choice; it does not clear the draft.
  const note = page.getByLabel("Note for Synthetic eggs",{exact:true});
  const noteToggle = (name:string)=>row("eggs").getByRole("button",{name,exact:true});
  await expect(note).toBeHidden();
  await expect(noteToggle("Add note")).toHaveAttribute("aria-expanded","false");
  await noteToggle("Add note").click();
  await expect(noteToggle("Hide note")).toHaveAttribute("aria-expanded","true");
  await note.fill("Checked second shelf");
  await noteToggle("Hide note").click();
  await expect(note).toBeHidden();
  await expect(noteToggle("Show note")).toHaveAttribute("aria-expanded","false");
  await noteToggle("Show note").click();
  await expect(note).toHaveValue("Checked second shelf");
  await expect(noteToggle("Hide note")).toHaveAttribute("aria-expanded","true");
  await expect(page.getByLabel("Note for Synthetic flour",{exact:true})).toBeHidden();
  await noteToggle("Hide note").click();
  expect(writes).toHaveLength(writesBeforeKeyboard);
  await weigh("flour").click();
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
  if (tabletLayout) {
    await expect(saveCounts).toBeEnabled();
    await expect(saveCounts).toBeInViewport({ratio:1});
    // Applying a total must not silently save or submit the count.
    expect(quantities.has("flour")).toBe(false);
    await expect(page.getByText("Calculated quantity is not saved yet.",{exact:true})).toBeVisible();
    await captureTablet("ipad-mini-applied-not-saved");
  }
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
  await page.getByRole("button",{name:"Save my counts",exact:true}).click();
  await expect(page.getByText("Count progress saved",{exact:true})).toBeVisible();
  const entries=writes.flatMap(w=>w.path.endsWith("/entries") && w.body!=="unexpected" ? w.body.lines??[] : []).filter(line=>line.counted_quantity!=="0");
  expect(entries).toEqual(expect.arrayContaining([
    expect.objectContaining({item_id:"eggs",counted_quantity:"6",note:"Checked second shelf"}),
    expect.objectContaining({item_id:"flour",package_measurements:[{profile_id:"flour-profile",gross_g:"310"}],sealed_packages:[{profile_id:"flour-profile",quantity:1}]}),
    expect.objectContaining({item_id:"sauce",package_measurements:[{profile_id:"sauce-profile",gross_g:"425"}]}),
  ]));
  expect(writes.some(w=>w.path.endsWith("/entries")&&w.body!=="unexpected"&&w.body.lines?.some(line=>line.item_id==="eggs"&&line.counted_quantity==="0"))).toBe(true);
  for(const line of entries.filter(line=>line.item_id!=="eggs")) expect(line.counted_quantity).toBeUndefined();
  await page.reload();
  await expect(quantity("eggs")).toHaveValue("6");
  await expect(quantity("flour")).toHaveValue("1250");
  await expect(quantity("sauce")).toHaveValue("300");
  await expect(note).toBeVisible();
  await expect(note).toHaveValue("Checked second shelf");
  await expect(noteToggle("Hide note")).toHaveAttribute("aria-expanded","true");
  await expect(page.getByLabel("Note for Synthetic flour",{exact:true})).toBeHidden();
  await weigh("flour").click();
  panel=page.getByRole("region",{name:"Count packs or containers for Synthetic flour"});
  await panel.getByLabel(/^Choose a matching setup/).selectOption("flour-profile");
  await expect(panel.getByLabel("Opened pack 1 weight (g)",{exact:true})).toBeVisible();
  if (info.project.name === "desktop-chromium") {
    await page.setViewportSize({width:810,height:1080});
    await noOverflow();
    await capture("tablet-width-reused-setup");
  }
  expect(writes.filter(w=>w.path.endsWith("/package-profiles"))).toHaveLength(2);
  expect(writes.some(w=>w.body==="unexpected")).toBe(false);
});
