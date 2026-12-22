import { expect, type Page } from "@playwright/test";
const rotated=new Map<string,string>();
export function passwordFor(user:string,temporary:string){return rotated.get(user)??temporary}
export async function finishTemporaryPassword(page:Page,user:string,temporary:string){
  await expect(page).toHaveURL(/\/(dashboard|counts|change-password)(?:\?.*)?$/);
  if(new URL(page.url()).pathname!=="/change-password")return;
  const next=temporary+"-personal";
  await page.getByLabel("Temporary password").fill(temporary);
  await page.getByLabel("New password",{exact:true}).fill(next);
  await page.getByLabel("Confirm new password").fill(next);
  await page.getByRole("button",{name:"Save password & continue"}).click();
  await expect(page).toHaveURL(/\/(dashboard|counts)$/);
  rotated.set(user,next);
}
