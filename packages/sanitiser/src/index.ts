// SPDX-License-Identifier: AGPL-3.0-or-later
// The sanitiser of user-produced HTML and Markdown in the browser (NFR-SEC-010, T-API-10;
// application-security.md, "Browser"; #70, decision 9). The rules are those of the API service
// (`rules.ts`, compiled from datalab_common/sanitiser/rules.json): tags, attributes per tag, and a
// pattern each kept value must match. Every link gets rel="noopener noreferrer". Markdown is
// rendered (CommonMark with tables and strike-through, raw HTML allowed), then sanitised.
import createDOMPurify, { type WindowLike } from "dompurify";
import MarkdownIt from "markdown-it";

import { RULES } from "./rules.js";

export interface Sanitiser {
  html: (text: string) => string;
  markdown: (text: string) => string;
}

const patterns = new Map<string, RegExp>(
  Object.entries(RULES.values).map(([name, pattern]) => [name, new RegExp(pattern, "i")]),
);
const allowed = new Map<string, ReadonlySet<string>>(
  Object.entries(RULES.attributes).map(([tag, names]) => [tag, new Set<string>(names)]),
);
const everyAttribute = [...new Set(Object.values(RULES.attributes).flat())];

/** Whether `value` may stay on `attribute` of `element`. */
export function keeps(element: string, attribute: string, value: string): boolean {
  if (!(allowed.get(element)?.has(attribute) ?? false)) {
    return false;
  }
  const pattern = patterns.get(`${element}.${attribute}`);
  return pattern === undefined || pattern.test(value);
}

/** A sanitiser bound to a window: the page's own, or one made by a test. */
export function createSanitiser(window: WindowLike): Sanitiser {
  const purify = createDOMPurify(window);
  purify.addHook("uponSanitizeAttribute", (node, data) => {
    if (!keeps(node.nodeName.toLowerCase(), data.attrName, data.attrValue)) {
      data.keepAttr = false;
    }
  });
  purify.addHook("afterSanitizeAttributes", (node) => {
    if (node.nodeName.toLowerCase() === "a") {
      node.setAttribute("rel", RULES.link_rel);
    }
  });
  const options = {
    ALLOWED_TAGS: [...RULES.tags],
    ALLOWED_ATTR: everyAttribute,
    // The patterns above decide which addresses stay.
    ALLOWED_URI_REGEXP: /^/,
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
    FORBID_CONTENTS: [...RULES.removed_with_content],
    KEEP_CONTENT: true,
    SAFE_FOR_TEMPLATES: false,
  };
  const markdown = new MarkdownIt("commonmark", { html: true }).enable(["table", "strikethrough"]);
  const html = (text: string): string => purify.sanitize(text, options);
  return { html, markdown: (text: string) => html(markdown.render(text)) };
}
