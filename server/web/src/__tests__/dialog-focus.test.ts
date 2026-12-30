// L1: the keyboard around the dialogs of the web client (web-frontend "Dialogs keep the focus").
import { expect, test } from "vitest";
import { open, byText, click, settle } from "./harness";

const GA = { me: { is_group_admin: true } };
const key = async (k: string, shiftKey = false) => {
  const e = new KeyboardEvent("keydown", { key: k, shiftKey, bubbles: true, cancelable: true });
  document.activeElement!.dispatchEvent(e);
  await settle(); await settle();
  return e;
};
const dialog = () => document.querySelector("#overlay-root [role=dialog]");
const press = async (el: Element | null) => { (el as HTMLElement).focus(); await click(el); };

test("Escape gives the focus back to the button that opened the dialog, although the page was redrawn", async () => {
  await open("/group/members", GA);
  const before = document.querySelector('[data-action="ga-link-new"]')!;
  await press(before);
  expect(dialog()!.contains(document.activeElement)).toBe(true);
  await key("Escape");
  expect(dialog()).toBeNull();
  expect(before.isConnected).toBe(false);
  expect((document.activeElement as HTMLElement).dataset.action).toBe("ga-link-new");
});

test("the row's own button gets it back, and the page when the button is gone", async () => {
  await open("/api-access");
  const revoke = () => [...document.querySelectorAll<HTMLElement>('[data-action="api-revoke"]')];
  const id = revoke()[1].dataset.id;
  await press(revoke()[1]);
  await key("Escape");
  expect((document.activeElement as HTMLElement).dataset.id).toBe(id);
  await press(revoke()[1]);
  await click(byText("#overlay-root button", "Revoke key"));
  expect(revoke().some((b) => b.dataset.id === id)).toBe(false);
  expect(document.activeElement).not.toBe(document.body);
});

test("Tab goes round inside the open dialog, both ways, and comes back into it", async () => {
  await open("/group/members", GA);
  await press(document.querySelector('[data-action="ga-link-new"]'));
  const all = [...dialog()!.querySelectorAll<HTMLElement>("button, select")];
  all.at(-1)!.focus();
  expect((await key("Tab")).defaultPrevented).toBe(true);
  expect(document.activeElement).toBe(all[0]);
  await key("Tab", true);
  expect(document.activeElement).toBe(all.at(-1));
  all[1].focus();
  expect((await key("Tab")).defaultPrevented).toBe(false); // in the middle the browser moves on
  (document.activeElement as HTMLElement).blur();
  await key("Tab");
  expect(document.activeElement).toBe(all[0]);
});

test("the phone menu is one of them: focus inside, Tab goes round, Escape and the backdrop close it, focus returns", async () => {
  await open("/api-access");
  const toggle = () => document.querySelector<HTMLElement>('[data-action="toggle-nav"]')!;
  const menu = document.getElementsByClassName("sidebar"), isOpen = () => document.querySelector(".shell")!.getAttribute("data-nav") === "open";
  await press(toggle());
  expect(isOpen()).toBe(true);
  expect(menu[0].contains(document.activeElement)).toBe(true);
  expect(document.querySelector(".main")!.hasAttribute("inert")).toBe(true);
  const all = [...menu[0].querySelectorAll<HTMLElement>("a, button")];
  all.at(-1)!.focus();
  await key("Tab");
  expect(document.activeElement).toBe(all[0]);
  await key("Tab", true);
  expect(document.activeElement).toBe(all.at(-1));
  await key("Escape");
  expect(isOpen()).toBe(false);
  expect(document.querySelector(".main")!.hasAttribute("inert")).toBe(false);
  expect(document.activeElement).toBe(toggle());
  await press(toggle());
  await click(document.querySelector(".shell > .overlay"));
  expect(isOpen()).toBe(false);
  expect(document.activeElement).toBe(toggle());
});
