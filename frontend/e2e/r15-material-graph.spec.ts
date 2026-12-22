import { passwordFor, finishTemporaryPassword } from "./helpers/temporaryPassword";
import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const email=process.env.E2E_OWNER_EMAIL,password=process.env.E2E_OWNER_PASSWORD;
test.skip(!email||!password,"Explicit isolated acceptance credentials required");
test.use({extraHTTPHeaders:{"X-Requested-With":"HiddenOasisInventory"}});

async function login(page:Page,user=email!,secret=password!){await page.goto('/login');await page.getByLabel('Email address').fill(user);await page.locator('input[name="password"]').fill(passwordFor(user,secret));await page.getByRole('button',{name:'Sign in'}).click();await finishTemporaryPassword(page,user,secret);await expect(page).toHaveURL(/\/(dashboard|counts)$/)}
async function capture(page:Page,name:string,project:string){if(!process.env.R15_EVIDENCE_DIR)return;await mkdir(process.env.R15_EVIDENCE_DIR,{recursive:true});await writeFile(path.join(process.env.R15_EVIDENCE_DIR,`${project}-${name}.png`),await page.screenshot({fullPage:true}))}

test('complete material graph stays in review and exposes held formula inputs',async({page},info)=>{
  await login(page);const before=await(await page.request.get('/api/v1/items')).json();
  await page.goto('/production/materials');
  await page.getByLabel('Material graph JSON').setInputFiles(path.resolve(process.cwd(),'../docs/r15/review/review-bundle.json'));
  await page.getByRole('button',{name:'Save review preview'}).click();
  await expect(page.getByRole('heading',{name:'Review candidates'}).locator('..')).toContainText('413');
  await expect(page.getByRole('heading',{name:'Blocked formulas'}).locator('..')).toContainText('200');
  await page.getByLabel('Material type',{exact:true}).selectOption('STOCKED_SEMI');
  await page.getByLabel('Find a material').fill('Roasted garlic paste');
  await expect(page.getByText('1 matching candidates.',{exact:false})).toBeVisible();
  await page.getByLabel('Inspect a formula').selectOption('SM-BUFFALO-V1');
  await expect(page.getByRole('heading',{name:'SM-BUFFALO-V1'})).toBeVisible();
  await expect(page.getByText('less than 1 cup (30 tsp)',{exact:false})).toBeVisible();
  await expect(page.getByText('OWNER_KITCHEN_APPROVAL_REQUIRED',{exact:false})).toBeVisible();
  expect((await(await page.request.get('/api/v1/items')).json()).length).toBe(before.length);
  await capture(page,'material-review',info.project.name);
});

test('personal counter records a prepared zero separately from unknown quantity and resumes it',async({page},info)=>{
  await login(page);const run=randomUUID().slice(0,8),secret=randomUUID()+randomUUID();
  const location=await(await page.request.post('/api/v1/locations',{data:{code:`OBS-${run}`,name:`Synthetic physical survey ${run}`}})).json();
  const user=`observe-${run}@example.com`;
  const created=await page.request.post('/api/v1/users',{data:{email:user,full_name:`Synthetic observer ${run}`,password:secret,role:'counter',location_ids:[location.id]}});expect(created.status()).toBe(201);
  await login(page,user,secret);
  const count=await(await page.request.post('/api/v1/counts',{data:{location_id:location.id}})).json();
  await page.goto(`/counts/${count.id}`);
  await page.getByText('Report a missing item or unclear count',{exact:true}).click();
  await page.getByLabel('Item name',{exact:true}).fill(`Synthetic cooked paste ${run}`);
  await page.getByLabel('Category',{exact:true}).fill('Kitchen preparation');
  await page.getByLabel('Brand and pack label').fill('Actual synthetic control label');
  await page.getByLabel('Observed unit',{exact:true}).fill('g');
  await page.getByLabel('Observed quantity (blank if unknown)').fill('0');
  await page.getByLabel('Physical stock form',{exact:true}).selectOption('Prepared: cooked');
  await page.getByLabel('Batch label or current / trial version').fill('CONTROL-SYNTHETIC');
  await page.getByLabel('Lot number, if printed').fill('SYNTHETIC-LOT');
  await page.getByLabel('Count note',{exact:true}).fill('Synthetic fixture only; physically checked empty shelf.');
  await page.getByRole('button',{name:'Save observation'}).click();
  await expect(page.getByText('Observed: 0 g',{exact:false})).toBeVisible();
  await page.getByText('Report a missing item or unclear count',{exact:true}).click();
  await page.getByLabel('Item name',{exact:true}).fill(`Synthetic unknown raw stock ${run}`);
  await page.getByLabel('Category',{exact:true}).fill('Raw ingredient');
  await page.getByLabel('Brand and pack label').fill('Unclear synthetic label — supervisor review');
  await page.getByLabel('Observed unit',{exact:true}).fill('g');
  await page.getByLabel('Physical stock form',{exact:true}).selectOption('Purchased / raw');
  await page.getByLabel('Count note',{exact:true}).fill('Synthetic fixture: quantity unknown, needs weighing.');
  await page.getByRole('button',{name:'Save observation'}).click();
  await expect(page.getByText('Observed: quantity unknown g',{exact:false})).toBeVisible();
  await page.reload();await expect(page.getByText('Observed: 0 g',{exact:false})).toBeVisible();
  const detail=await(await page.request.get(`/api/v1/counts/${count.id}/detail`)).json();
  expect(detail.exceptions[0].physical_observation.quantity).toBe('0');
  expect(detail.exceptions.some((row:{physical_observation:{quantity:string|null}})=>row.physical_observation.quantity===null)).toBe(true);
  expect((await page.request.get('/api/v1/items')).status()).toBe(403);
  expect(JSON.stringify(detail)).not.toContain('average_cost');
  await capture(page,'physical-observation',info.project.name);
});

test('actual production records labelled output yield and allocated cost',async({page},info)=>{
  await login(page);const run=randomUUID().slice(0,8),secret=randomUUID()+randomUUID();
  const location=await(await page.request.post('/api/v1/locations',{data:{code:`PREP-${run}`,name:`Synthetic production ${run}`}})).json();
  const category=await(await page.request.post('/api/v1/categories',{data:{name:`Synthetic R15 ${run}`}})).json();
  const units=await(await page.request.get('/api/v1/units')).json();let grams=units.find((u:{code:string})=>u.code==='G');
  if(!grams)grams=await(await page.request.post('/api/v1/units',{data:{code:'G',name:'Gram',precision:4}})).json();
  async function item(sku:string,kind:string){return(await page.request.post('/api/v1/items',{data:{sku,name:sku,category_id:category.id,base_unit_id:grams.id,material_kind:kind}})).json()}
  const raw=await item(`RAW-${run}`,'purchased'),output=await item(`PREP-${run}`,'semi_finished');
  expect((await page.request.post('/api/v1/stock/receipts',{data:{location_id:location.id,lines:[{item_id:raw.id,quantity:'1000',unit_cost:'2'}]}})).status()).toBe(201);
  const reviewer=`review-${run}@example.com`;
  expect((await page.request.post('/api/v1/users',{data:{email:reviewer,full_name:`Synthetic reviewer ${run}`,password:secret,role:'inventory_manager',location_ids:[location.id]}})).status()).toBe(201);
  const signed=await page.request.post('/api/v1/auth/login',{data:{email:reviewer,password:secret}});const temporaryToken=(await signed.json()).access_token;const changed=await page.request.post("/api/v1/auth/change-password",{headers:{Authorization:"Bearer "+temporaryToken},data:{current_password:secret,new_password:secret+"-personal"}});expect(changed.status()).toBe(200);const token=(await changed.json()).access_token;
  const recipe=await(await page.request.post('/api/v1/recipes',{headers:{Authorization:`Bearer ${token}`},data:{code:`RECIPE-${run}`,name:`Synthetic preparation ${run}`,output_item_id:output.id,yield_quantity:'100',formulation_role:'control',lines:[{ingredient_item_id:raw.id,quantity:'100'}]}})).json();
  expect((await page.request.post(`/api/v1/recipes/${recipe.id}/approve`,{headers:{Authorization:`Bearer ${(await(await page.request.post('/api/v1/auth/login',{data:{email,password}})).json()).access_token}`}})).status()).toBe(200);
  await login(page);
  const batch=await(await page.request.post('/api/v1/production-batches',{data:{recipe_id:recipe.id,location_id:location.id,planned_quantity:'100'}})).json();
  await page.goto(`/production/batches/${batch.id}`);await page.getByRole('button',{name:'Start batch',exact:true}).click();
  await expect(page.getByRole('button',{name:'Complete and post'})).toBeEnabled();
  await page.getByRole('row').filter({hasText:raw.sku}).locator('input[type="number"]').fill('110');
  await page.getByPlaceholder('Total output',{exact:true}).fill('90');
  await page.getByPlaceholder('Rejected / waste output').fill('10');
  await page.getByLabel('Output batch / lot label').fill(`SYNTHETIC-${run}`);
  await page.getByLabel('Manufactured date',{exact:true}).fill('2026-12-02');
  await page.getByLabel('Verified expiry date',{exact:true}).fill('2099-01-01');
  await page.getByRole('button',{name:'Complete and post'}).click();
  await expect(page.getByRole('heading',{name:'Posted production record'})).toBeVisible();
  await expect(page.getByRole('cell',{name:`SYNTHETIC-${run}`,exact:true})).toBeVisible();
  const balances=await(await page.request.get(`/api/v1/stock/balances?location_id=${location.id}`)).json();
  expect(Number(balances.find((r:{item_id:string})=>r.item_id===raw.id).quantity)).toBe(890);
  expect(Number(balances.find((r:{item_id:string})=>r.item_id===output.id).quantity)).toBe(80);
  await capture(page,'production-record',info.project.name);
});
