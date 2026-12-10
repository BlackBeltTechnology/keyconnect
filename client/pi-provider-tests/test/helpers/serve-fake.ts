// Run the fake until killed (manual checks with a real pi): prints its URL.
import { startFake } from "./fake-server.ts";
import { readFileSync } from "node:fs";
const fake = await startFake({ models: JSON.parse(readFileSync(new URL("../fixtures/models.json", import.meta.url), "utf8")) });
console.log(fake.url);
setInterval(() => {}, 1 << 30);
