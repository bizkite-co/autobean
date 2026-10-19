"use strict";

const fs = require("node:fs");
const path = require("node:path");

const nunjucks = require("nunjucks");
const MarkdownIt = require("markdown-it");

const markdown = new MarkdownIt({ html: false, linkify: true, breaks: false });

function money(value) {
  const raw = String(value ?? "").trim();
  if (!raw) {
    return "";
  }
  const negative = raw.startsWith("-");
  const unsigned = negative ? raw.slice(1) : raw;
  const [whole, fraction = ""] = unsigned.split(".");
  if (!/^\d+$/.test(whole) || (fraction !== "" && !/^\d+$/.test(fraction))) {
    return raw;
  }
  const cents = (fraction + "00").slice(0, 2);
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${negative ? "-" : ""}$${grouped}.${cents}`;
}

function usdate(value) {
  if (!value) {
    return "";
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value));
  if (!match) {
    return String(value);
  }
  return `${match[2]}/${match[3]}/${match[1]}`;
}

function quantity(value) {
  const raw = String(value ?? "");
  if (!/^-?\d+(\.\d+)?$/.test(raw)) {
    return raw;
  }
  return raw.includes(".") ? raw.replace(/\.?0+$/, "") : raw;
}

function main() {
  const templatePath = process.argv[2];
  if (!templatePath) {
    console.error("usage: render_njk.cjs <template.njk>");
    process.exit(2);
  }
  const resolved = path.resolve(templatePath);
  const invoice = JSON.parse(fs.readFileSync(0, "utf8"));
  const env = nunjucks.configure(path.dirname(resolved), { autoescape: true, noCache: true });
  env.addFilter("markdown", (value) => new nunjucks.runtime.SafeString(markdown.render(String(value ?? ""))));
  env.addFilter("money", money);
  env.addFilter("usdate", usdate);
  env.addFilter("qty", quantity);
  process.stdout.write(env.render(path.basename(resolved), { invoice }));
}

main();
