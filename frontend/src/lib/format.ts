const indian = new Intl.NumberFormat("en-IN");
const zone = "Asia/Kolkata";

export function money(value: string | null) {
  if (value === null) return "Unavailable";
  const [whole, fraction = ""] = value.replace(/^-/, "").split(".");
  return `${value.startsWith("-") ? "−" : ""}₹${indian.format(BigInt(whole))}${/^0*$/.test(fraction) ? "" : `.${fraction.padEnd(2, "0")}`}`;
}

export function quantity(value: string) {
  return value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
}

export function day(value: string, options: Intl.DateTimeFormatOptions = { day: "numeric", month: "short", year: "numeric" }) {
  return new Intl.DateTimeFormat("en-IN", { timeZone: zone, ...options }).format(new Date(value));
}

export function today() {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(new Date());
  return ["year", "month", "day"].map((type) => parts.find((part) => part.type === type)?.value).join("-");
}

export function label(value: string) {
  return value.replaceAll("_", " ").replace(/^./, (first) => first.toUpperCase());
}
