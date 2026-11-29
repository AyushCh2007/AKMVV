// The API applies the same gate independently before parsing or correcting drafts.
export const unusableTranscript = "Voice recognition didn't produce usable text. Try again or enter the details manually.";

const letter = /\p{L}/u;
const decimal = /\p{Nd}/u;
const latin = /\p{Script=Latin}/u;
const devanagari = /[\u0900-\u097f]/u;

function hasLoop(parts: string[], maxPeriod: number, minimumRepeats: number, minimumWidth: number) {
  for (let start = 0; start < parts.length; start++) {
    for (let period = 1; period <= maxPeriod && start + period * minimumRepeats <= parts.length; period++) {
      const unit = parts.slice(start, start + period);
      if (unit.every((part) => /^\p{Nd}+$/u.test(part))) continue;
      let end = start + period;
      while (end + period <= parts.length && unit.every((part, offset) => parts[end + offset] === part)) end += period;
      const width = end - start;
      if (width >= Math.max(minimumWidth, period * minimumRepeats) && width * 5 >= parts.length * 3) return true;
    }
  }
  return false;
}

export function usableTranscript(text: string) {
  const normalized = text.trim().normalize("NFKC");
  const characters = [...normalized.toLowerCase()];
  if (!characters.length || characters.length > 2000) return false;
  let supported = 0;
  let unsupported = 0;
  for (const char of characters) {
    if (!letter.test(char) && !decimal.test(char)) continue;
    if (/[0-9]/u.test(char) || latin.test(char) || devanagari.test(char) && char !== "ॐ") supported++;
    else unsupported++;
  }
  if (!supported || unsupported > supported) return false;
  const words = normalized.toLowerCase().match(/[\p{L}\p{M}\p{Nd}]+/gu) ?? [];
  return !hasLoop(words, 4, 3, 3) && !hasLoop([...words.join("")], 12, 4, 12);
}
