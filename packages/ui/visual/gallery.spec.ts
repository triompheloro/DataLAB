// SPDX-License-Identifier: AGPL-3.0-or-later
// The gallery in Chromium (WP-M1-15, acceptance criteria 1 to 5 and 7). Unlike the component
// tests in jsdom, the page is laid out and painted: axe also checks colour contrast here.
import { createRequire } from "node:module";

import { expect, type Page, test } from "@playwright/test";

const AXE = createRequire(import.meta.url).resolve("axe-core/axe.min.js");
const PAGES = ["foundations", "controls", "overlays", "feedback", "editing", "code"] as const;
const THEMES = ["light", "dark"] as const;
const ORIGIN = "http://127.0.0.1:4310";

declare global {
  interface Window {
    blocked: string[];
    axe: {
      run: (
        context: Document,
        options: object,
      ) => Promise<{ violations: { id: string; nodes: { target: string[] }[] }[] }>;
    };
  }
}

/** Open a gallery page with its fonts loaded, recording every request it makes. */
async function open(page: Page, name: string, theme: string): Promise<string[]> {
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));
  await page.goto(`/?page=${name}&theme=${theme}`);
  await page.getByRole("heading", { level: 1 }).waitFor();
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
  return requests;
}

/** The automatic WCAG 2.2 AA rules, colour contrast included. */
async function violations(page: Page): Promise<string[]> {
  if (!(await page.evaluate(() => "axe" in window))) {
    await page.addScriptTag({ path: AXE });
  }
  const result = await page.evaluate(() =>
    window.axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    }),
  );
  return result.violations.map(
    (violation) =>
      `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(", ")}`,
  );
}

for (const name of PAGES) {
  for (const theme of THEMES) {
    test(`${name}, ${theme}: no accessibility violation, nothing from elsewhere, as pictured [NFR-USE-002] [FR-NAV-007]`, async ({
      page,
    }) => {
      const requests = await open(page, name, theme);
      expect(await violations(page)).toEqual([]);
      expect(requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
      await expect(page).toHaveScreenshot(`${name}-${theme}.png`, { fullPage: true });
    });
  }

  test(`${name}: switching theme moves nothing [FR-NAV-007]`, async ({ page }) => {
    await open(page, name, "light");
    const boxes = () =>
      page.evaluate(() =>
        [...document.querySelectorAll("body *")].map((element) => {
          const box = element.getBoundingClientRect();
          return [box.x, box.y, box.width, box.height]
            .map((value) => Math.round(value * 10) / 10)
            .join(",");
        }),
      );
    const light = await boxes();
    await page.evaluate(() => {
      document.documentElement.dataset.theme = "dark";
    });
    expect(await boxes()).toEqual(light);
  });

  test(`${name}: every control is reached by Tab and shows its focus [FR-NAV-008] [NFR-USE-002]`, async ({
    page,
  }) => {
    await open(page, name, "light");
    // A tooltip shown on focus is not a focus indicator: hidden here, so that only the ring counts.
    await page.addStyleTag({ content: ".dl-tooltip { display: none !important; }" });
    const seen = new Set<string>();
    const unseen: string[] = [];
    for (let step = 0; step < 200; step += 1) {
      await page.keyboard.press("Tab");
      // The area of the focused control: its own box and the first enclosing box that is laid out
      // (a hidden native input inside its label, the edge beside a width control), and the frame of a field.
      const focus = await page.evaluate(() => {
        const element = document.activeElement;
        if (element === null || element === document.body) {
          return null;
        }
        const path = (node: Element): string =>
          node.parentElement === null
            ? node.tagName
            : `${path(node.parentElement)}>${node.tagName}${String([...node.parentElement.children].indexOf(node))}`;
        let area = element.getBoundingClientRect();
        for (
          let node = element.parentElement;
          node !== null && area.width * area.height < 64;
          node = node.parentElement
        ) {
          area = node.getBoundingClientRect();
        }
        // A field draws its ring on its whole frame, around the focused value.
        const frame = element.closest(".dl-control")?.getBoundingClientRect();
        if (frame !== undefined) {
          const left = Math.min(area.left, frame.left);
          const top = Math.min(area.top, frame.top);
          area = new DOMRect(
            left,
            top,
            Math.max(area.right, frame.right) - left,
            Math.max(area.bottom, frame.bottom) - top,
          );
        }
        const pad = 6;
        const x = Math.max(0, area.left - pad);
        const y = Math.max(0, area.top - pad);
        return {
          path: path(element),
          name: element.getAttribute("aria-label") ?? element.textContent.slice(0, 40),
          clip: {
            x,
            y,
            width: Math.min(window.innerWidth - x, area.width + 2 * pad),
            height: Math.min(window.innerHeight - y, area.height + 2 * pad),
          },
        };
      });
      if (focus === null || seen.has(focus.path)) {
        break;
      }
      seen.add(focus.path);
      // The indicator is what differs between focused and not: the same area, focus removed.
      const focused = await page.screenshot({
        clip: focus.clip,
        animations: "disabled",
        caret: "hide",
      });
      const element = await page.evaluateHandle(() => document.activeElement);
      await page.evaluate(() => {
        (document.activeElement as HTMLElement | null)?.blur();
      });
      const plain = await page.screenshot({
        clip: focus.clip,
        animations: "disabled",
        caret: "hide",
      });
      await element.evaluate((node) => {
        (node as HTMLElement).focus();
      });
      if (focused.equals(plain)) {
        unseen.push(focus.name === "" ? focus.path : focus.name);
      }
    }
    expect(seen.size).toBeGreaterThan(3);
    expect(unseen).toEqual([]);
  });
}

test.describe("states shown by acting on the gallery", () => {
  for (const theme of THEMES) {
    test(`dialog, popover, menu and tooltip open, ${theme} [NFR-USE-002] [FR-NAV-008]`, async ({
      page,
    }) => {
      await open(page, "overlays", theme);
      await page.getByRole("button", { name: "Delete dataset…" }).click();
      const dialog = page.getByRole("dialog", { name: "Delete the dataset Sales?" });
      await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
      expect(await violations(page)).toEqual([]);
      await expect(page).toHaveScreenshot(`dialog-${theme}.png`);
      await page.keyboard.press("Escape");
      await expect(page.getByRole("button", { name: "Delete dataset…" })).toBeFocused();

      await page.getByRole("button", { name: "Filter" }).click();
      await expect(page.getByRole("dialog", { name: "Filter rows" })).toBeVisible();
      expect(await violations(page)).toEqual([]);
      await expect(page).toHaveScreenshot(`popover-${theme}.png`);
      await page.keyboard.press("Escape");

      await page.getByRole("button", { name: "Actions", exact: true }).click();
      await expect(page.getByRole("menu", { name: "Actions" })).toBeVisible();
      expect(await violations(page)).toEqual([]);
      await expect(page).toHaveScreenshot(`menu-${theme}.png`);
      await page.keyboard.press("Escape");

      await page.getByRole("button", { name: "Share" }).hover();
      await expect(page.getByRole("tooltip")).toHaveText("Share");
      await expect(page).toHaveScreenshot(`tooltip-${theme}.png`);
    });

    test(`toasts, ${theme} [NFR-USE-002]`, async ({ page }) => {
      await open(page, "feedback", theme);
      await page.getByRole("button", { name: "Show toasts" }).click();
      await expect(page.getByRole("alert")).toContainText("failed");
      expect(await violations(page)).toEqual([]);
      await expect(page).toHaveScreenshot(`toasts-${theme}.png`);
    });

    test(`hover, focus and pressed, ${theme} [NFR-USE-002]`, async ({ page }) => {
      await open(page, "controls", theme);
      const publish = page.getByRole("button", { name: "Publish", exact: true });
      await publish.hover();
      await expect(page.getByRole("region", { name: "Button", exact: true })).toHaveScreenshot(
        `button-hover-${theme}.png`,
      );
      await page.mouse.move(0, 0);
      await publish.focus();
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      await expect(publish).toBeFocused();
      await expect(page.getByRole("region", { name: "Button", exact: true })).toHaveScreenshot(
        `button-focus-${theme}.png`,
      );
      await page.getByRole("textbox", { name: "Name" }).focus();
      await expect(page.getByRole("region", { name: "Input", exact: true })).toHaveScreenshot(
        `input-focus-${theme}.png`,
      );
      await page.getByRole("combobox", { name: "Column", exact: true }).click();
      await expect(page.getByRole("listbox")).toBeVisible();
      await expect(page).toHaveScreenshot(`select-open-${theme}.png`);
    });
  }

  test("the side panel's width follows the arrows of its control and is remembered [FR-NAV-008]", async ({
    page,
  }) => {
    await open(page, "overlays", "light");
    const fields = page.getByRole("region", { name: "Fields" });
    const width = page.getByRole("slider", { name: "Width of fields" });
    const before = (await fields.boundingBox())?.width ?? 0;
    await width.focus();
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await expect(width).toHaveValue("312");
    expect((await fields.boundingBox())?.width).toBe(before + 32);
    await page.keyboard.press("End");
    await expect(width).toHaveValue("552");
    await page.reload();
    await expect(page.getByRole("slider", { name: "Width of fields" })).toHaveValue("552");
    await page.getByRole("button", { name: "Hide fields" }).click();
    await expect(page.getByRole("region", { name: "Fields" })).toHaveCount(0);
    await page.getByRole("button", { name: "Show fields" }).press("Enter");
    await expect(page.getByRole("region", { name: "Fields" })).toBeVisible();
  });

  for (const theme of THEMES) {
    test(`completion open in the expression input and in SQL, ${theme} [FR-EXPR-010] [FR-CODE-009] [NFR-USE-002]`, async ({
      page,
    }) => {
      await open(page, "code", theme);
      const formula = page.getByRole("textbox", { name: "Formula", exact: true });
      await formula.click();
      await page.keyboard.press("ControlOrMeta+a");
      await page.keyboard.type("su");
      await expect(page.getByRole("option", { name: /SUM/u })).toBeVisible();
      // The documentation of the function is beside the list.
      await expect(page.locator(".cm-completionInfo")).toContainText("Adds numbers.");
      expect(await violations(page)).toEqual([]);
      await expect(page.getByRole("region", { name: "Expression input" })).toHaveScreenshot(
        `completion-expression-${theme}.png`,
      );
      // Esc closes the list and keeps the text; the focus is not held: Tab leaves.
      await page.keyboard.press("Escape");
      await expect(page.getByRole("option")).toHaveCount(0);
      await expect(formula).toBeFocused();
      await page.keyboard.press("Tab");
      await expect(formula).not.toBeFocused();

      const sql = page.getByRole("textbox", { name: "SQL query, with an error", exact: true });
      await sql.click();
      await page.keyboard.press("ControlOrMeta+End");
      await page.keyboard.type(" sa");
      await expect(page.getByRole("option", { name: /Sales/u })).toBeVisible();
      expect(await violations(page)).toEqual([]);
      await expect(page.getByRole("region", { name: "Code editor" })).toHaveScreenshot(
        `completion-sql-${theme}.png`,
      );
    });
  }

  test("the completion list and the documentation stay inside the viewport at 320 px [NFR-USE-003] [FR-EXPR-010]", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await open(page, "code", "light");
    const formula = page.getByRole("textbox", { name: "Formula", exact: true });
    await formula.click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("su");
    await expect(page.getByRole("option", { name: /SUM/u })).toBeVisible();
    await expect(page.locator(".cm-completionInfo")).toBeVisible();
    const outside = await page.evaluate(() =>
      [...document.querySelectorAll(".cm-tooltip, .cm-completionInfo")]
        .map((element) => {
          const box = element.getBoundingClientRect();
          return { left: box.left, right: box.right, width: box.width };
        })
        .filter((box) => box.width > 0 && (box.left < -0.5 || box.right > window.innerWidth + 0.5)),
    );
    expect(outside).toEqual([]);
    // CodeMirror ignores Enter for 75 ms after the list opens, against accidental choices.
    await page.waitForTimeout(150);
    await page.keyboard.press("Enter");
    // The signature help under the input wraps instead of overflowing.
    await page.keyboard.type("(1, ");
    const signature = page.locator(".dl-expression__signature").first();
    await expect(signature).toContainText("SUM(number1, [number2], …)");
    const box = await signature.boundingBox();
    expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(320);
  });

  test("under the application's content security policy the editors work and raise no violation [NFR-SEC-006] [FR-CODE-009]", async ({
    page,
  }) => {
    // The policy of the gateway (application-security.md): no inline style, no outside origin.
    const policy =
      "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; " +
      "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; worker-src 'self' blob:; " +
      "frame-ancestors 'none'; base-uri 'none'; form-action 'self'";
    await page.route("**/*", async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        headers: { ...response.headers(), "content-security-policy": policy },
      });
    });
    await page.addInitScript(() => {
      window.blocked = [];
      document.addEventListener("securitypolicyviolation", (event) => {
        window.blocked.push(`${event.violatedDirective} ${event.blockedURI}`);
      });
    });
    const requests = await open(page, "code", "light");
    const formula = page.getByRole("textbox", { name: "Empty formula", exact: true });
    await formula.click();
    await page.keyboard.type("su");
    await expect(page.getByRole("option", { name: /SUM/u })).toBeVisible();
    await expect(page.locator(".cm-completionInfo")).toBeVisible();
    // The editor is styled although its styles are not in a <style> element: its frame is drawn.
    expect(
      await formula.evaluate(
        (node) => getComputedStyle(node.closest(".cm-editor") ?? node).borderTopWidth,
      ),
    ).toBe("1px");
    expect(await page.evaluate(() => window.blocked)).toEqual([]);
    expect(requests.filter((url) => !url.startsWith(ORIGIN))).toEqual([]);
  });

  test("an error is announced: the list of errors is in a live region [FR-EXPR-009] [NFR-USE-002]", async ({
    page,
  }) => {
    await open(page, "code", "light");
    const live = page.locator(".dl-code__live").first();
    await expect(live).toHaveAttribute("aria-live", "polite");
    const broken = page.getByRole("textbox", { name: "Formula with an error", exact: true });
    await expect(broken).toHaveAttribute("aria-describedby", /problems/u);
    await expect(
      page.locator(".dl-code__problems", { hasText: "No column is named Amont" }),
    ).toBeVisible();
  });

  test("the expression input completes from the keyboard [FR-NAV-008]", async ({ page }) => {
    await open(page, "code", "light");
    const formula = page.getByRole("textbox", { name: "Formula", exact: true });
    await formula.click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("su");
    await expect(page.getByRole("option", { name: /SUM/u })).toBeVisible();
    // CodeMirror ignores Enter for 75 ms after the list opens, against accidental choices.
    await page.waitForTimeout(150);
    await page.keyboard.press("Enter");
    await page.keyboard.type("(1, ");
    await expect(page.locator(".dl-expression__signature").first()).toContainText(
      "SUM(number1, [number2], …)",
    );
    await expect(page.getByRole("region", { name: "Expression input" })).toHaveScreenshot(
      "expression-signature.png",
    );
  });
});
