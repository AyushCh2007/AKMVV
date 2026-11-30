import { ApiError } from "../../lib/api";
import type { DraftKind, Posted, Transaction, Unit, VoiceQueryResult } from "../../lib/contracts";
import { money, quantity } from "../../lib/format";
import { say, type VoiceLanguage } from "./audio";

export type Feedback = { en: string; hi: string; mixed: string };
export type FeedbackMode = VoiceLanguage | "mixed";

export function feedbackMode(language: VoiceLanguage, transcript: string): FeedbackMode {
  if (language !== "auto") return language;
  if (/[\u0900-\u097f]/.test(transcript)) return "hi";
  return /\b(?:kitna|kitni|bacha|bachi|udhaar|udhar|rupaye|rupay|diya|diye|chawal|chini|abhi)\b/i.test(transcript) ? "mixed" : "en";
}

export function feedbackText(text: Feedback, language: FeedbackMode) {
  return language === "hi" ? text.hi : language === "mixed" ? text.mixed : text.en;
}

export function speakFeedback(text: Feedback, mode: FeedbackMode, enabled: boolean) {
  say(feedbackText(text, mode === "mixed" ? "mixed" : "en"), text.hi, mode === "hi" ? "hi" : "en", enabled);
}

const names: Record<DraftKind, [string, string]> = {
  sale: ["Sale", "बिक्री"], purchase: ["Purchase", "खरीद"], expense: ["Expense", "खर्च"],
  credit: ["Credit entry", "उधार"], repayment: ["Repayment", "भुगतान"],
};

export function receiptFeedback(kind: DraftKind, receipt: Posted, record?: Transaction): Feedback {
  const customer = record?.customer_name_snapshot;
  const amount = record ? money(record.amount) : null;
  const [en, hi] = names[kind];
  if (kind === "repayment" && receipt.balance !== null) {
    const balance = money(receipt.balance);
    return {
      en: `${amount ? amount + " repayment" : "Repayment"} recorded. ${customer ? customer + " owes" : "Remaining balance is"} ${balance}.`,
      hi: `${amount ? amount + " का " : ""}भुगतान दर्ज हुआ। ${customer ? customer + " का " : ""}बाकी उधार ${balance} है।`,
      mixed: `${amount ? amount + " ka " : ""}repayment record ho gaya. ${customer ? customer + " ka " : ""}${balance} baaki hai.`,
    };
  }
  if (kind === "sale" && record?.payment_method === "credit") {
    return {
      en: `${customer ? customer + "’s credit" : "Credit"} sale of ${amount} recorded.`,
      hi: `${customer ? customer + " की " : ""}${amount} की उधार बिक्री दर्ज हुई।`,
      mixed: `${customer ? customer + " ki " : ""}${amount} ki udhaar sale record ho gayi.`,
    };
  }
  const label = kind === "sale" && record?.payment_method === "upi" ? "UPI sale"
    : kind === "sale" && record?.payment_method === "cash" ? "Cash sale" : en;
  return {
    en: `${label}${amount ? " of " + amount : ""} recorded successfully.`,
    hi: `${amount ? amount + " की " : ""}${hi} दर्ज हुई।`,
    mixed: `${amount ? amount + " ka " : ""}${label.toLowerCase()} record ho gaya.`,
  };
}

const units: Record<Unit, [string, string, string]> = {
  kg: ["kilogram", "kilograms", "किलो"], g: ["gram", "grams", "ग्राम"], L: ["litre", "litres", "लीटर"],
  ml: ["millilitre", "millilitres", "मिलीलीटर"], pcs: ["piece", "pieces", "पीस"], pack: ["pack", "packs", "पैक"],
};

export function queryFeedback(answer: Extract<VoiceQueryResult, { status: "answered" }>): Feedback {
  const name = answer.entity.name;
  if (answer.kind === "balance") {
    const balance = money(answer.balance);
    return quantity(answer.balance) === "0"
      ? { en: `${name} has no outstanding balance.`, hi: `${name} का कोई उधार बाकी नहीं है।`, mixed: `${name} ka koi udhaar baaki nahi hai.` }
      : { en: `${name} has ${balance} outstanding.`, hi: `${name} का ${balance} उधार बाकी है।`, mixed: `${name} ka ${balance} udhaar baaki hai.` };
  }
  const amount = quantity(answer.quantity);
  const [one, many, hindi] = units[answer.unit];
  return amount === "0"
    ? { en: `${name} is currently out of stock.`, hi: `${name} अभी स्टॉक में नहीं है।`, mixed: `${name} abhi stock mein nahi hai.` }
    : { en: `You have ${amount} ${amount === "1" ? one : many} of ${name} remaining.`,
      hi: `${name} का ${amount} ${hindi} स्टॉक बाकी है।`, mixed: `${name} ka ${amount} ${amount === "1" ? one : many} stock baaki hai.` };
}

export function fieldFeedback(field: string, ambiguous: boolean): Feedback {
  const [en, hi] = field === "customer_id" ? ["customer", "ग्राहक"]
    : field === "amount" ? ["amount in rupees", "रुपयों में रकम"]
    : field === "payment_method" ? ["payment method", "भुगतान का तरीका"]
    : field.includes("product") || field === "items" ? ["product", "सामान"] : ["highlighted detail", "दिखाई गई जानकारी"];
  return ambiguous
    ? { en: `Choose the intended ${en}, or enter it manually.`, hi: `सही ${hi} चुनें या खुद दर्ज करें।`, mixed: `Sahi ${en} chunein ya khud enter karein.` }
    : { en: `Please provide the ${en}. You can enter it manually.`, hi: `${hi} बताएं या खुद दर्ज करें।`, mixed: `${en} batayein ya khud enter karein.` };
}

export function errorFeedback(error: unknown): Feedback | undefined {
  if (!(error instanceof ApiError)) return;
  if (error.code === "repayment_context_expired" || error.code === "not_found" || error.code === "invalid_repayment_follow_up")
    return { en: error.message, hi: "विवरण फिर से जांचें या नया अनुरोध करें।", mixed: "Details dobara check karein ya naya request karein." };
  if (error.code === "unsupported_voice_query")
    return { en: error.message, hi: "एक सामान का स्टॉक या एक ग्राहक का बाकी उधार पूछें।", mixed: "Ek item ka stock ya ek customer ka baaki udhaar poochhein." };
  if (error.status === 503 || error.status === 504)
    return { en: error.message, hi: "आवाज़ सेवा अभी उपलब्ध नहीं है। आप लिखकर जारी रख सकते हैं।", mixed: "Voice abhi unavailable hai. Aap type karke continue kar sakte hain." };
}
