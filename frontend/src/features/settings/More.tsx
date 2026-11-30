import { ChevronRight, PackagePlus, Receipt, Settings as SettingsIcon, Store } from "lucide-react";
import { useRef, useState } from "react";
import { Link } from "../../app/navigation";
import { Action, Badge, Button, Card, ErrorNotice, Field, Header, Loading, Notice } from "../../components/ui";
import { api, useResource } from "../../lib/api";
import { useConnection } from "../../lib/connectivity";
import type { Shop } from "../../lib/contracts";
import type { AudioProcessing, VoiceLanguage } from "../voice/audio";
import { saveVoicePreferences, voicePreferences } from "../voice/preferences";
import { InstallationSettings } from "../pwa/install";

const links = [
  ["/purchases", "Purchases", "View purchases and replenish stock", PackagePlus],
  ["/expenses", "Expenses", "View and record shop expenses", Receipt],
  ["/shop", "Shop profile", "Shop name and contact details", Store],
  ["/settings", "Settings", "Voice availability and manual entry", SettingsIcon],
] as const;

export function More() {
  return <><Header title="More" /><div className="stack">{links.map(([href, title, text, Icon]) =>
    <Link className="entry-row" href={href} key={href}>
      <div className="flex min-w-0 items-center gap-3"><span className="icon-tile"><Icon aria-hidden /></span>
        <span><strong>{title}</strong><small>{text}</small></span></div><ChevronRight aria-hidden size={20} />
    </Link>)}</div></>;
}

export function Settings() {
  const { online } = useConnection();
  const [preferences, setPreferences] = useState(voicePreferences);
  function update(next: typeof preferences) {
    setPreferences(next);
    saveVoicePreferences(next);
  }
  return <><Header title="Settings" back="/more" /><div className="stack">
    <InstallationSettings />
    <Card className="stack"><h2>Voice preferences</h2>
      <Field label="Recognition language"><select value={preferences.language} onChange={(event) =>
        update({ ...preferences, language: event.target.value as VoiceLanguage })}>
        <option value="auto">Automatic / Hinglish</option><option value="en">English</option><option value="hi">Hindi</option>
      </select></Field>
      <Field label="Microphone processing" hint="Raw requests that the browser turn off noise suppression, echo cancellation and automatic gain control.">
        <select value={preferences.processing} onChange={(event) =>
          update({ ...preferences, processing: event.target.value as AudioProcessing })}>
          <option value="processed">Browser processing</option><option value="raw">Raw microphone</option>
        </select>
      </Field>
      <Button tone="secondary" aria-pressed={preferences.feedback} onClick={() => update({ ...preferences, feedback: !preferences.feedback })}>
        Spoken feedback {preferences.feedback ? "on" : "off"}
      </Button>
      <p className="text-secondary">Spoken feedback uses a local English or Hindi voice when your device provides one.</p>
    </Card>
    {online && <Card className="stack"><h2>Manual entry</h2><p>Record a sale, purchase, expense, credit or repayment by typing the details.</p>
      <div><Action to="/new/sale" tone="secondary">Enter manually</Action></div></Card>}
    <Card className="stack"><div className="flex items-center justify-between gap-2"><h2>Demo data</h2>
      <Badge tone="muted">Reset unavailable</Badge></div><p className="text-secondary">AKMVV uses fictional shop records for demonstration.</p></Card>
  </div></>;
}

export function ShopProfile({ refreshShop }: { refreshShop: () => void }) {
  const shop = useResource<Shop>("/shop");
  return <div className="form-page"><Header title="Shop profile" back="/more" />
    {shop.loading && <Loading />}<ErrorNotice error={shop.error} retry={shop.retry} />
    {shop.data && <ProfileForm shop={shop.data} refreshShop={refreshShop} />}
  </div>;
}

function ProfileForm({ shop, refreshShop }: { shop: Shop; refreshShop: () => void }) {
  const [name, setName] = useState(shop.name);
  const [nameEdited, setNameEdited] = useState(false);
  const defaultDemoName = !nameEdited && /^ayush kirana\s*\(fictional demo\)$/i.test(name);
  const [phone, setPhone] = useState(shop.phone ?? "");
  const [address, setAddress] = useState(shop.address ?? "");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>();
  const submitting = useRef(false);
  return <Card><form className="stack" onSubmit={async (event) => {
    event.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError(undefined);
    setSaved(false);
    try {
      const result = await api<Shop>("/shop", { method: "PATCH", body: { name, phone: phone || null, address: address || null } });
      setName(result.name);
      setPhone(result.phone ?? "");
      setAddress(result.address ?? "");
      setSaved(true);
      refreshShop();
    } catch (cause) { setError(cause); }
    finally { setBusy(false); submitting.current = false; }
  }}>
    <ErrorNotice error={error} />
    {saved && <Notice success>Shop profile saved.</Notice>}
    <fieldset className="form-grid" disabled={busy}>
      <Field label="Shop name" hint={defaultDemoName ? "The stored demo name stays in place until you edit this field." : undefined}>
        <input required maxLength={120} value={defaultDemoName ? "Demo shop" : name} onChange={(e) => {
          setNameEdited(true); setName(e.target.value); setSaved(false);
        }} />
      </Field>
      <Field label="Phone (optional)"><input type="tel" maxLength={40} value={phone} onChange={(e) => { setPhone(e.target.value); setSaved(false); }} /></Field>
      <Field label="Address (optional)"><textarea maxLength={500} value={address} onChange={(e) => { setAddress(e.target.value); setSaved(false); }} /></Field>
      <Field label="Business timezone"><input readOnly value={shop.timezone} /></Field>
    </fieldset>
    <div className="actions"><Action to="/more" tone="secondary">Back to More</Action><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save shop profile"}</Button></div>
  </form></Card>;
}
