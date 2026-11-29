import type { AudioProcessing, VoiceLanguage } from "./audio";

const key = "akmvv:voice-preferences";
export const activeVoiceDraft = "akmvv:voice-draft";

export type VoicePreferences = { language: VoiceLanguage; feedback: boolean; processing: AudioProcessing };

export function voicePreferences(): VoicePreferences {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "null");
    return { language: saved?.language === "hi" || saved?.language === "en" ? saved.language : "auto",
      feedback: saved?.feedback === true, processing: saved?.processing === "raw" ? "raw" : "processed" };
  } catch {
    return { language: "auto", feedback: false, processing: "processed" };
  }
}

export function saveVoicePreferences(preferences: VoicePreferences) {
  try { localStorage.setItem(key, JSON.stringify(preferences)); } catch { /* Storage is optional. */ }
}

export function voiceReview(draftId: string, kind: string, editing = false) {
  return `/new/${kind}?draft=${draftId}${editing ? "&edit=1" : ""}`;
}
