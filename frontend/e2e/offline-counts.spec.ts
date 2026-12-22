import { passwordFor, finishTemporaryPassword } from "./helpers/temporaryPassword";
import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { offlineOrigin } from "./helpers/offlineOrigin";
const application = process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3300";
const email = process.env.E2E_OWNER_EMAIL, password = process.env.E2E_OWNER_PASSWORD;
test.skip(!email || !password, "Explicit isolated acceptance credentials required");
test.use({ extraHTTPHeaders: { "X-Requested-With": "HiddenOasisInventory" } });
async function login(page: Page, user = email!, secret = password!, origin = application) {
  await page.goto(origin + '/login'); await page.getByLabel('Email address').fill(user); await page.locator('input[name="password"]').fill(passwordFor(user,secret));
  await page.getByRole('button', { name: 'Sign in', exact: true }).click(); await finishTemporaryPassword(page,user,secret); await expect(page).toHaveURL(/\/(dashboard|counts)$/);
}
async function prepare(page: Page, origin = application) {
  await login(page, email!, password!, origin); const ownerToken = (await (await page.request.post("/api/v1/auth/login",{data:{email,password}})).json()).access_token; const run = randomUUID().slice(0, 8), secret = randomUUID() + randomUUID();
  const location = await (await page.request.post('/api/v1/locations', { data: { code: `OFF-${run}`, name: `Synthetic offline area ${run}` } })).json();
  const user = `offline-${run}@example.com`;
  const account=await page.request.post('/api/v1/users', { data: { email: user, full_name: 'Synthetic offline counter', password: secret, role: 'counter', location_ids: [location.id] } });expect(account.status()).toBe(201);
  await login(page, user, secret, origin);
  const count = await (await page.request.post('/api/v1/counts', { data: { location_id: location.id } })).json();
  await page.goto(`${origin}/counts/offline?count=${count.id}`);
  await page.getByLabel('Open count to prepare').selectOption(count.id);
  await page.getByRole('button', { name: 'Prepare offline copy', exact: true }).click();
  await expect(page.getByText(`${count.count_number} is ready for offline counting on this device.`, { exact: true })).toBeVisible({ timeout: 60000 });
  await expect.poll(() => page.evaluate(() => !!navigator.serviceWorker.controller)).toBe(true);
  return { count, user, secret, ownerToken, userId:(await account.json()).id };
}
async function save(page: Page, quantity: string) {
  await page.getByLabel('Search ingredients', { exact: true }).fill('Fresh garlic');
  await page.getByRole('button', { name: 'Record Fresh garlic', exact: true }).click();
  await page.getByLabel('Observed quantity · leave blank if unknown').fill(quantity);
  await page.getByLabel('Actual count unit', { exact: true }).fill('kg');
  await page.getByLabel('Actual shelf or area', { exact: true }).fill('Actual synthetic kitchen shelf');
  await page.getByRole('button', { name: 'Save on this device', exact: true }).click();
  await expect(page.getByText('Fresh garlic: saved on this device, waiting to sync.', { exact: false })).toBeVisible();
}
test('counter prepares once, saves without internet, reloads offline and syncs zero/unknown/weight exactly once', async ({ page, context, browserName }) => {
  test.setTimeout(150000); const proxy = browserName === 'webkit' ? await offlineOrigin(application) : null;
  try {
  const { count } = await prepare(page, proxy?.url || application);
  if (proxy) await proxy.stop(); else await context.setOffline(true);
  await page.reload();
  await expect(page.getByText('Offline · save on this device', { exact: true })).toBeVisible();
  await page.getByLabel('Search ingredients', { exact: true }).fill('Fresh garlic');
  await page.getByRole('button', { name: 'Record Fresh garlic', exact: true }).click();
  await page.getByLabel('Observed quantity · leave blank if unknown').fill('1.25');
  await page.getByLabel('Actual count unit', { exact: true }).fill('kg');
  await page.getByLabel('Actual shelf or area', { exact: true }).fill('Actual synthetic kitchen shelf');
  await expect(page.getByText('Form saved on this device', { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel('Observed quantity · leave blank if unknown')).toHaveValue('1.25');
  await page.getByRole('button', { name: 'Save on this device', exact: true }).click();
  await expect(page.getByText('1 waiting to sync', { exact: true })).toBeVisible();
  await save(page, '0'); await save(page, '');
  await expect(page.getByText('3 waiting to sync', { exact: true })).toBeVisible();
  await page.reload(); await expect(page.getByText('3 waiting to sync', { exact: true })).toBeVisible();
  if (proxy) { await proxy.start(); await page.getByRole('button', { name: 'Check connection', exact: true }).click(); } else await context.setOffline(false);
  await page.getByRole('button', { name: 'Sync saved counts', exact: true }).click();
  await expect(page.getByText('3 observation(s) saved online for supervisor review.', { exact: false })).toBeVisible();
  await expect(page.getByText('0 waiting to sync', { exact: true })).toBeVisible();
  const detail = await (await page.request.get(`/api/v1/counts/${count.id}/detail`)).json();
  expect(detail.exceptions).toHaveLength(3); expect(detail.posted_document_id).toBeNull(); expect(detail.status).toBe('open');
  expect(detail.exceptions.map((e: { physical_observation: { quantity: string | null } }) => e.physical_observation.quantity).sort()).toEqual(['0', '1.25', null].sort());
  expect(detail.exceptions.every((e: { physical_observation: { captured_at: string } }) => !!e.physical_observation.captured_at)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2)).toBe(true);
  } finally { await proxy?.stop(); }
});
test('a lost acknowledgement retries safely after review handoff while unsent entries stay on the device', async ({ page }) => {
  test.setTimeout(150000); const { count } = await prepare(page); await save(page, '2'); await save(page, '3');
  await page.evaluate(() => { const w = window as typeof window & { originalOfflineFetch?: typeof fetch; lostOfflineRequests?: number }; w.originalOfflineFetch = window.fetch; w.lostOfflineRequests = 0; window.fetch = async (...args) => { const response = await w.originalOfflineFetch!(...args); if (String(args[0]).endsWith('/exceptions') && args[1]?.method === 'POST') { w.lostOfflineRequests!++; throw new TypeError('Synthetic lost acknowledgement after server commit'); } return response; }; });
  await page.getByRole('button', { name: 'Sync saved counts', exact: true }).click();
  await expect(page.locator('main > [role="alert"]')).toContainText('Sync stopped:');
  expect(await page.evaluate(() => (window as typeof window & { lostOfflineRequests?: number }).lostOfflineRequests)).toBe(1);
  await page.evaluate(() => { window.fetch = (window as typeof window & { originalOfflineFetch: typeof fetch }).originalOfflineFetch; });
  expect((await page.request.post(`/api/v1/counts/${count.id}/handoff-observations`)).status()).toBe(200);
  await page.getByRole('button', { name: 'Sync saved counts', exact: true }).click();
  await expect(page.locator('main > [role="alert"]')).toContainText('Only open counts accept observations');
  await expect(page.getByText('1 waiting to sync', { exact: true })).toBeVisible();
  await expect(page.getByText('1 saved online', { exact: true })).toBeVisible();
  const detail = await (await page.request.get(`/api/v1/counts/${count.id}/detail`)).json(); expect(detail.exceptions).toHaveLength(1); expect(detail.posted_document_id).toBeNull();
});
test('account switching and expired authentication keep another staff member’s unsynced counts private and intact', async ({ page }) => {
  test.setTimeout(150000); const { count, user, secret } = await prepare(page); await save(page, '4');
  await page.evaluate(() => { const w = window as typeof window & { originalOfflineFetch?: typeof fetch }; w.originalOfflineFetch = window.fetch; window.fetch = (...args) => String(args[0]).endsWith('/auth/me') ? Promise.resolve(new Response('{"detail":"Synthetic expired session"}', { status: 401, headers: { 'Content-Type': 'application/json' } })) : w.originalOfflineFetch!(...args); });
  await page.getByRole('button', { name: 'Sync saved counts', exact: true }).click();
  await expect(page.locator('main > [role="alert"]')).toContainText('Your sign-in expired'); await expect(page.getByText('1 waiting to sync', { exact: true })).toHaveCount(0);
  await page.evaluate(() => { window.fetch = (window as typeof window & { originalOfflineFetch: typeof fetch }).originalOfflineFetch; }); await login(page); await page.goto('/counts/offline');
  await expect(page.getByText('1 waiting to sync', { exact: true })).toHaveCount(0);
  await login(page, user, secret); await page.goto('/counts/offline'); await expect(page.getByText('1 waiting to sync', { exact: true })).toBeVisible();
  const before = await (await page.request.get(`/api/v1/counts/${count.id}/detail`)).json(); expect(before.exceptions).toHaveLength(0);
  await page.getByRole('button', { name: 'Sync saved counts', exact: true }).click(); await expect(page.getByText('0 waiting to sync', { exact: true })).toBeVisible();
});
test('failed local storage writes retain the form and never claim the count was saved', async ({ page }) => {
  test.setTimeout(150000); await prepare(page);
  await page.getByLabel('Search ingredients', { exact: true }).fill('Fresh garlic'); await page.getByRole('button', { name: 'Record Fresh garlic', exact: true }).click();
  await page.getByLabel('Observed quantity · leave blank if unknown').fill('1'); await page.getByLabel('Actual count unit', { exact: true }).fill('kg'); await page.getByLabel('Actual shelf or area').fill('Actual synthetic shelf');
  await page.evaluate(() => { const original = IDBObjectStore.prototype.put; IDBObjectStore.prototype.put = function (...args) { if (this.name === 'entries' || this.name === 'drafts') throw new DOMException('Synthetic full device', 'QuotaExceededError'); return original.apply(this, args as Parameters<typeof original>); }; });
  await page.getByRole('button', { name: 'Save on this device', exact: true }).click();
  await expect(page.locator('main > [role="alert"]')).toContainText('Not saved:'); await expect(page.getByLabel('Observed quantity · leave blank if unknown')).toHaveValue('1');
  await expect(page.getByText('0 waiting to sync', { exact: true })).toBeVisible();
});

test('stocktake desk keeps active and cancelled sessions separate and carries over search', async ({ page }) => {
  await login(page);
  const run = randomUUID().slice(0,8);
  const name = `Synthetic bakery ${run}`;
  const place = await page.request.post('/api/v1/locations', {data:{code:`DESK-${run}`,name}});
  expect(place.status()).toBe(201);
  const location = await place.json();
  async function makeCount(){
    const response = await page.request.post('/api/v1/counts',{data:{location_id:location.id}});
    expect(response.status()).toBe(201);
    return response.json();
  }
  const active = await makeCount(), closed = await makeCount();
  expect((await page.request.post(`/api/v1/counts/${closed.id}/cancel-guided`)).status()).toBe(200);
  expect((await page.request.post(`/api/v1/counts/${active.id}/exceptions`,{data:{
    request_key:`desk-${run}`,item_name:"Synthetic flour",category:"Dry",brand_pack:"Synthetic test bag",
    count_note:"Recorded on fixture shelf",observed_unit:"kg",physical_observation:{quantity:0,stock_form:"Purchased / raw"},
  }})).status()).toBe(201);
  await page.goto('/counts');
  await page.getByRole('textbox',{name:'Search counts or locations'}).fill(name);
  await page.getByRole('button',{name:'Search',exact:true}).click();
  const live = page.getByRole('list',{name:'Active count sessions'});
  await expect(live.getByRole('heading',{name,exact:true})).toBeVisible();
  const activeCard=live.getByRole('listitem').filter({has:page.getByRole('link',{name:active.count_number,exact:true})});
  await expect(activeCard.getByText(/^1 observation saved(?:\b|$)/)).toBeVisible();
  await expect(live.getByRole('link',{name:active.count_number,exact:true})).toBeVisible();
  await expect(live.getByRole('link',{name:closed.count_number,exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'History',exact:true}).click();
  const history = page.getByRole('list',{name:'Count history'});
  const closedRow = history.getByRole('listitem').filter({has: page.getByRole('link',{name:closed.count_number,exact:true})});
  await expect(closedRow.getByRole('link',{name:closed.count_number,exact:true})).toBeVisible();
  await expect(closedRow.getByText('Cancelled',{exact:true})).toBeVisible();
  await expect(history.getByRole('link',{name:active.count_number,exact:true})).toHaveCount(0);
  await expect(page.getByRole('textbox',{name:'Search counts or locations'})).toHaveValue(name);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+2)).toBe(true);
  await page.getByRole('button',{name:'Active counts',exact:true}).click();
  await expect(live.getByRole('link',{name:`Continue counting · ${active.count_number}`,exact:true})).toBeVisible();
});

test("remote temporary reset locks cached actor on reconnect; personal password restores only own unsynced count", async ({page,context,browserName}) => {
  test.setTimeout(150000);test.skip(browserName==="webkit","Chromium isolated offline network simulation for remote reset.");
  const {count,user,userId,ownerToken}=await prepare(page);
  await context.setOffline(true);await page.reload();await save(page,"4");
  await expect(page.getByText("1 waiting to sync",{exact:true})).toBeVisible();
  const next=randomUUID()+randomUUID();
  const reset=await page.request.post(`/api/v1/users/${userId}/temporary-password`,{headers:{Authorization:"Bearer "+ownerToken},data:{password:next}});
  expect(reset.status()).toBe(200);await context.setOffline(false);
  await expect(page.getByText("Sign in while connected to prepare or reopen your saved counts.",{exact:true})).toBeVisible();
  await expect(page.getByText("1 waiting to sync",{exact:true})).toHaveCount(0);
  expect((await page.request.get(`/api/v1/counts/${count.id}/detail`)).status()).toBe(401);
  await page.goto("/login");await page.getByLabel("Email address").fill(user);await page.locator('input[name="password"]').fill(next);
  await page.getByRole("button",{name:"Sign in",exact:true}).click();await expect(page).toHaveURL(/change-password/);
  expect((await page.request.get("/api/v1/recipe-library")).status()).toBe(403);
  await page.goto("/counts/offline");await expect(page).toHaveURL(/change-password/);
  await finishTemporaryPassword(page,user,next);await page.goto(`/counts/offline?count=${count.id}`);
  await expect(page.getByText("1 waiting to sync",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Sync saved counts",exact:true}).click();
  await expect(page.getByText("0 waiting to sync",{exact:true})).toBeVisible();
  const detail=await (await page.request.get(`/api/v1/counts/${count.id}/detail`)).json();
  expect(detail.exceptions).toHaveLength(1);
  expect(detail.exceptions[0].physical_observation.quantity).toBe("4");
});
