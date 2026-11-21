// SPDX-License-Identifier: AGPL-3.0-or-later
// Frontend module boundaries of repository.md, "Module boundaries", "Frontend" rules 1 to 3.
// A file's place is read from its path ("apps/web/src/<area>/…" or "packages/<name>/…"), so the
// rule also applies to the negative fixtures under tools/lint/fixtures.
import path from "node:path";

const NETWORK_GLOBALS = ["fetch", "XMLHttpRequest", "WebSocket", "EventSource"];
const EDITOR_ALLOWED_AREAS = new Set(["doc", "data", "i18n"]);
const NETWORK_AREAS = new Set(["doc", "data"]);

/** Where a file sits: { kind: "web", area, editor } | { kind: "package", name } | null. */
function place(file) {
  const parts = file.split(path.sep);
  for (let i = parts.length - 1; i >= 0; i -= 1) {
    if (parts.at(i) === "apps" && parts.at(i + 1) === "web" && parts.at(i + 2) === "src") {
      const area = parts.at(i + 3) ?? "";
      const editor = area === "editors" ? (parts.at(i + 4) ?? "") : "";
      return { kind: "web", area, editor };
    }
    if (parts.at(i) === "packages" && parts.at(i + 1)) {
      return { kind: "package", name: parts.at(i + 1) };
    }
  }
  return null;
}

/** Where an import points, or null for a third-party module. */
function target(file, source) {
  if (source.startsWith(".")) {
    return place(path.resolve(path.dirname(file), source));
  }
  const match = /^@datalab\/([^/]+)/.exec(source);
  if (!match) {
    return null;
  }
  return match[1] === "web"
    ? { kind: "web", area: "", editor: "" }
    : { kind: "package", name: match[1] };
}

function importViolation(from, to) {
  if (
    from.kind === "package" &&
    from.name === "ui" &&
    !(to.kind === "package" && to.name === "ui")
  ) {
    return "packages/ui imports nothing from DataLab (rule 1)";
  }
  if (from.kind === "web" && from.area === "editors" && to.kind === "web") {
    const sameEditor =
      to.area === "editors" && (to.editor === from.editor || to.editor === "shared");
    if (!sameEditor && !EDITOR_ALLOWED_AREAS.has(to.area)) {
      const name = to.area === "editors" ? `editors/${to.editor}` : to.area || "the application";
      return `an editor imports only src/doc, src/data, src/i18n, editors/shared and packages, not ${name} (rule 2)`;
    }
  }
  return null;
}

function mayUseNetwork(from) {
  if (from.kind === "web") {
    return NETWORK_AREAS.has(from.area);
  }
  return from.name === "api-client";
}

const moduleBoundaries = {
  meta: {
    type: "problem",
    docs: { description: "Enforce the frontend module boundaries of repository.md" },
    schema: [],
    messages: {
      boundary: "Module boundary: {{reason}}.",
      network:
        "Module boundary: '{{name}}' is used only in packages/api-client, src/doc and src/data (rule 3).",
    },
  },
  create(context) {
    const from = place(context.filename);
    if (from === null) {
      return {};
    }
    const check = (node) => {
      if (node.source?.type !== "Literal" || typeof node.source.value !== "string") {
        return;
      }
      const to = target(context.filename, node.source.value);
      const reason = to === null ? null : importViolation(from, to);
      if (reason !== null) {
        context.report({ node: node.source, messageId: "boundary", data: { reason } });
      }
    };
    return {
      ImportDeclaration: check,
      ExportNamedDeclaration: check,
      ExportAllDeclaration: check,
      ImportExpression: check,
      "Program:exit"(program) {
        if (mayUseNetwork(from)) {
          return;
        }
        const scope = context.sourceCode.getScope(program);
        for (const reference of scope.through) {
          if (NETWORK_GLOBALS.includes(reference.identifier.name)) {
            context.report({
              node: reference.identifier,
              messageId: "network",
              data: { name: reference.identifier.name },
            });
          }
        }
      },
    };
  },
};

// Literal styles in apps/web (conventions.md, "Styling"; WP-M1-15, acceptance criterion 6; #77,
// decision 11): colours, lengths and style objects come from packages/ui and its tokens.
const COLOUR =
  /(?:^|[\s:(,])#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(/i;
const LENGTH = /(?:^|[\s:(,])-?\d*\.?\d+(?:px|rem|em|pt|vh|vw)\b/i;

function literalProblem(text) {
  if (COLOUR.test(text)) {
    return "a colour";
  }
  if (LENGTH.test(text)) {
    return "a length";
  }
  return null;
}

const literalStyle = {
  meta: {
    type: "problem",
    docs: { description: "No literal colour, spacing or font size outside packages/ui" },
    schema: [],
    messages: {
      literal:
        "Literal style: {{what}} is written in apps/web; use a component or a token of packages/ui.",
      style: "Literal style: a style attribute in apps/web; use a component of packages/ui.",
    },
  },
  create(context) {
    const from = place(context.filename);
    if (from === null || from.kind !== "web") {
      return {};
    }
    const check = (node, text) => {
      const what = typeof text === "string" ? literalProblem(text) : null;
      if (what !== null) {
        context.report({ node, messageId: "literal", data: { what } });
      }
    };
    return {
      Literal(node) {
        check(node, node.value);
      },
      TemplateElement(node) {
        check(node, node.value.cooked);
      },
      JSXAttribute(node) {
        if (node.name.type === "JSXIdentifier" && node.name.name === "style") {
          context.report({ node, messageId: "style" });
        }
      },
    };
  },
};

// Visible text comes from the translation files (repository.md, "Frontend" rule 4; NFR-USE-004;
// #85, decision 4): in apps/web, no letter in JSX text or in a literal child, nor in a literal
// string given to an attribute that is read or shown, a branch of a condition included. Text
// passed in other props (`message`, `label:` of an option) is found by the pseudo-locale test.
const VISIBLE_ATTRIBUTES = new Set(["aria-label", "title", "placeholder", "alt", "label"]);
const LETTER = /\p{L}/u;

const visibleText = {
  meta: {
    type: "problem",
    docs: { description: "No visible text outside the translation files in apps/web" },
    schema: [],
    messages: {
      text: "Visible text: '{{text}}' is written in apps/web; take it from the translation files.",
      attribute:
        "Visible text: the {{name}} attribute is written in apps/web; take it from the translation files.",
      expression:
        "Visible text: a literal child is written in apps/web; take it from the translation files.",
    },
  },
  create(context) {
    const from = place(context.filename);
    if (from === null || from.kind !== "web") {
      return {};
    }
    // A literal with a letter, also as a branch of `a ? "x" : "y"` or `a && "x"`.
    const literal = (node) => {
      if (node.type === "Literal") {
        return typeof node.value === "string" && LETTER.test(node.value);
      }
      if (node.type === "TemplateLiteral") {
        return node.quasis.some((part) => LETTER.test(part.value.cooked ?? ""));
      }
      if (node.type === "ConditionalExpression") {
        return literal(node.consequent) || literal(node.alternate);
      }
      if (node.type === "LogicalExpression") {
        return literal(node.left) || literal(node.right);
      }
      return false;
    };
    return {
      JSXText(node) {
        if (LETTER.test(node.value)) {
          context.report({
            node,
            messageId: "text",
            data: { text: node.value.trim().slice(0, 40) },
          });
        }
      },
      // A literal written as a child: `<p>{"Delete"}</p>`.
      JSXExpressionContainer(node) {
        const parent = node.parent?.type;
        if ((parent === "JSXElement" || parent === "JSXFragment") && literal(node.expression)) {
          context.report({ node, messageId: "expression" });
        }
      },
      JSXAttribute(node) {
        const name = node.name.type === "JSXIdentifier" ? node.name.name : "";
        if (!VISIBLE_ATTRIBUTES.has(name) || node.value === null) {
          return;
        }
        const value =
          node.value.type === "JSXExpressionContainer" ? node.value.expression : node.value;
        if (literal(value)) {
          context.report({ node, messageId: "attribute", data: { name } });
        }
      },
    };
  },
};

export default {
  rules: {
    "module-boundaries": moduleBoundaries,
    "literal-style": literalStyle,
    "visible-text": visibleText,
  },
};
