import { passwordFor, finishTemporaryPassword } from "./helpers/temporaryPassword";
import {expect,test,type Page} from "@playwright/test";
import {randomUUID} from "node:crypto";
import {mkdir,writeFile} from "node:fs/promises";
import path from "node:path";

const ownerEmail=process.env.E2E_OWNER_EMAIL,ownerPassword=process.env.E2E_OWNER_PASSWORD;
test.use({extraHTTPHeaders:{"X-Requested-With":"HiddenOasisInventory"}});
test.skip(!ownerEmail||!ownerPassword,"Explicit isolated acceptance credentials required");

async function signIn(page:Page,email:string,password:string){
  await page.goto('/login');await page.getByLabel('Email address').fill(email);
  await page.locator('input[name="password"]').fill(passwordFor(email,password));await page.getByRole('button',{name:'Sign in'}).click();
  await finishTemporaryPassword(page,email,password);
  await expect(page).toHaveURL(email===ownerEmail?/\/dashboard$/:/\/counts$/);
}

test('physical count saves packs, clears entries, recounts and posts once with independent review',async({page},testInfo)=>{
  test.setTimeout(120_000);
  async function capture(label:string){
    await page.evaluate(()=>{(document.activeElement as HTMLElement|null)?.blur();window.scrollTo(0,0)});
    const body=await page.screenshot({fullPage:true});
    await testInfo.attach(label,{body,contentType:'image/png'});
    if(process.env.R14_EVIDENCE_DIR){await mkdir(process.env.R14_EVIDENCE_DIR,{recursive:true});await writeFile(path.join(process.env.R14_EVIDENCE_DIR,`${testInfo.project.name}-${label}.png`),body)}
  }
  const run=randomUUID().slice(0,8),password=randomUUID()+randomUUID();
  await signIn(page,ownerEmail!,ownerPassword!);
  const created=await page.request.post('/api/v1/locations',{data:{code:`R14-${run}`,name:`Synthetic count freezer ${run}`}});expect(created.ok()).toBeTruthy();
  const location=await created.json();
  const categories=await(await page.request.get('/api/v1/categories')).json();
  async function unit(code:string,name:string){
    let units=await(await page.request.get('/api/v1/units')).json();
    if(!units.some((u:{code:string})=>u.code.toUpperCase()===code))await page.request.post('/api/v1/units',{data:{code,name,precision:4}});
    units=await(await page.request.get('/api/v1/units')).json();
    return units.find((u:{code:string})=>u.code.toUpperCase()===code);
  }
  const g=await unit('G','Gram'),kg=await unit('KG','Kilogram');
  const item=await(await page.request.post('/api/v1/items',{data:{sku:`R14-${run}`,name:`Synthetic flour ${run}`,category_id:categories[0].id,base_unit_id:g.id,standard_cost:'0.05'}})).json();
  expect((await page.request.post('/api/v1/stock/receipts',{data:{location_id:location.id,idempotency_key:`r14-receipt-${run}`,lines:[{item_id:item.id,quantity:'1300',unit_cost:'0.05'}]}})).ok()).toBeTruthy();
  const email=`fixture-counter-${run}@example.com`;
  await page.goto('/users');
  await page.getByLabel('Staff name',{exact:true}).fill(`Synthetic Counter ${run}`);
  await page.getByLabel('Staff email',{exact:true}).fill(email);
  await page.getByLabel('Temporary password',{exact:true}).fill(password);
  await page.getByRole('checkbox',{name:`${location.code} — ${location.name}`,exact:true}).check();
  await page.getByRole('button',{name:'Create personal account',exact:true}).click();
  await expect(page.getByText('Account created with access to the selected locations.',{exact:false})).toBeVisible();
  await signIn(page,email,password);
  expect((await page.request.get('/api/v1/items')).status()).toBe(403);
  const count=await(await page.request.post('/api/v1/counts',{data:{location_id:location.id,blind_count:false}})).json();
  const detail=await(await page.request.get(`/api/v1/counts/${count.id}/detail`)).json();
  expect(detail.blind_count).toBe(true);
  expect((await page.request.put(`/api/v1/counts/${count.id}/entries`,{data:{lines:detail.lines.map((line:{item_id:string})=>({item_id:line.item_id,counted_quantity:'0'}))}})).ok()).toBeTruthy();
  await page.goto(`/counts/${count.id}`);
  await page.getByLabel('Find an item, SKU or barcode').fill(item.sku);
  await expect(page.locator('thead th').filter({hasText:/^Snapshot$/})).toHaveCount(0);
  await expect(page.getByText('Count in grams',{exact:true})).toBeVisible();
  await page.getByText('Count packs or another unit',{exact:true}).click();
  await page.getByLabel(`Count unit for ${item.name}`,{exact:true}).selectOption(kg.id);
  await page.getByLabel(`Pack quantity for ${item.name}`).fill('1');
  await page.getByLabel(`Loose remainder for ${item.name}`).fill('250');
  await expect(page.getByText('Total: 1250 G',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Use total',exact:true}).click();
  await page.getByRole('button',{name:'Save my counts',exact:true}).click();
  await expect(page.getByText('Count progress saved',{exact:true})).toBeVisible();
  await page.reload();await page.getByLabel('Find an item, SKU or barcode').fill(item.sku);
  await expect(page.getByLabel(`Counted quantity for ${item.name}`)).toHaveValue('1250.0000');
  await page.getByLabel(`Counted quantity for ${item.name}`).fill('');
  await page.getByRole('button',{name:'Save my counts',exact:true}).click();
  await expect(page.getByText('Count progress saved',{exact:true})).toBeVisible();
  await page.reload();await page.getByLabel('Find an item, SKU or barcode').fill(item.sku);
  await expect(page.getByLabel(`Counted quantity for ${item.name}`)).toHaveValue('');
  await expect(page.getByRole('button',{name:'Submit saved count'})).toBeDisabled();
  await page.getByLabel(`Counted quantity for ${item.name}`).fill('1250');
  await page.getByRole('button',{name:'Save my counts',exact:true}).click();await expect(page.getByText('Count progress saved',{exact:true})).toBeVisible();
  await capture('r14-counter-entry');
  await page.getByRole('button',{name:'Submit saved count'}).click();await page.getByRole('button',{name:'Submit count',exact:true}).click();
  await expect(page.getByText('Count submitted for approval',{exact:true})).toBeVisible();
  await expect(page.locator('thead th').filter({hasText:/^Snapshot$/})).toHaveCount(0);
  await signIn(page,ownerEmail!,ownerPassword!);await page.goto(`/counts/${count.id}`);
  await page.getByLabel('Find an item, SKU or barcode').fill(item.sku);
  await expect(page.locator('thead th').filter({hasText:/^Snapshot$/})).toHaveCount(1);
  await capture('r14-independent-review');
  await page.getByLabel(`Request recount of ${item.name}`).check();
  await page.getByPlaceholder('Explain why selected lines must be counted again').fill('Synthetic fixture: verify loose remainder');
  await page.getByRole('button',{name:'Request selected recount'}).click();await expect(page.getByText('Recount requested',{exact:true})).toBeVisible();
  await signIn(page,email,password);await page.goto(`/counts/${count.id}`);
  await page.getByLabel('Find an item, SKU or barcode').fill(item.sku);
  await page.getByLabel(`Counted quantity for ${item.name}`).fill('1210');
  await page.getByRole('button',{name:'Save my counts',exact:true}).click();await expect(page.getByText('Count progress saved',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Submit saved count'}).click();await page.getByRole('button',{name:'Submit count',exact:true}).click();
  await expect(page.getByText('Count submitted for approval',{exact:true})).toBeVisible();
  await signIn(page,ownerEmail!,ownerPassword!);await page.goto(`/counts/${count.id}`);
  await page.getByRole('button',{name:'Approve and post',exact:true}).click();
  await page.getByRole('alertdialog').getByRole('button',{name:'Approve and post',exact:true}).click();
  await expect(page.getByText('Count approved and posted',{exact:true})).toBeVisible();
  const first=await(await page.request.get(`/api/v1/counts/${count.id}/detail`)).json();
  const retry=await(await page.request.post(`/api/v1/counts/${count.id}/approve-guided`)).json();
  expect(retry.posted_document_id).toBe(first.posted_document_id);
  const balances=await(await page.request.get(`/api/v1/stock/balances?location_id=${location.id}&item_id=${item.id}`)).json();
  expect(Number(balances[0].quantity)).toBe(1210);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth)).toBeLessThanOrEqual(2);
});
