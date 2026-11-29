import { createHash } from "node:crypto";
import { readFile, readdir, writeFile } from "node:fs/promises";

const dist = new URL("../dist/", import.meta.url);
const template = await readFile(new URL("sw.template.js", import.meta.url), "utf8");
const assets = (await readdir(new URL("assets/", dist))).filter((name) =>
  /\.(?:js|css|woff2?|png|svg|webp|jpe?g|avif)$/i.test(name));
const icons = (await readdir(new URL("icons/", dist))).filter((name) => name.endsWith(".png"));
const files = ["index.html", "manifest.webmanifest", ...assets.map((name) => `assets/${name}`),
  ...icons.map((name) => `icons/${name}`)].sort();
const hash = createHash("sha256").update(template);
for (const file of files) {
  const contents = await readFile(new URL(file, dist));
  hash.update(file).update("\0").update(createHash("sha256").update(contents).digest());
}
const worker = template.replace("__CACHE_VERSION__", hash.digest("hex").slice(0, 20))
  .replace("__STATIC_URLS__", JSON.stringify(files.map((file) => `/${file}`)));
await writeFile(new URL("sw.js", dist), worker);
