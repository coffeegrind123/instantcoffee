/** The New workspace picker's default (copied to apps/web/src/components/ by ovis-bundle.yml). */
import { expect, it } from "bun:test";
import { openPage } from "../lib/page.fixture.ts";
import { rememberAgent, rememberedAgent } from "./AgentPicker.tsx";

it("starts on pi until this browser chose, and keeps a choice of Shell", async () => {
  const page = openPage();
  try {
    expect(rememberedAgent()).toBe("pi");
    rememberAgent("");
    expect(rememberedAgent()).toBe("");
  } finally {
    await page.close();
  }
});
