import { Ellipsis, History, House, Mic, Package, ReceiptText } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Button, Notice } from "../components/ui";
import { VoiceAssistant } from "../features/voice/VoiceAssistant";
import { useResource } from "../lib/api";
import type { Shop } from "../lib/contracts";
import { offlineMessage, useConnection } from "../lib/connectivity";
import { Link } from "./navigation";

const links = [
  ["/", "Home", House], ["/inventory", "Inventory", Package], ["/khata", "Khata", ReceiptText],
  ["/history", "History", History], ["/more", "More", Ellipsis],
] as const;

function Navigation({ path }: { path: string }) {
  const section = path.match(/^\/(purchases|expenses|shop|settings)(\/|$)/) ? "/more" : path;
  return <nav className="nav-items" aria-label="Main navigation">
    {links.map(([href, label, Icon]) => <Link key={href} href={href} className="nav-link"
      aria-current={(href === "/" ? section === "/" : section === href || section.startsWith(href + "/")) ? "page" : undefined}>
      <Icon aria-hidden /><span>{label}</span>
    </Link>)}
  </nav>;
}

export function Shell({ path, children }: { path: string; children: (shop: Shop | undefined, voice: () => void, refreshShop: () => void) => ReactNode }) {
  const shop = useResource<Shop>("/shop");
  const { online } = useConnection();
  const businessBlocked = !online && path !== "/more" && path !== "/settings";
  const [voice, setVoice] = useState(false);
  const main = useRef<HTMLElement>(null);
  const lastPath = useRef(path);
  useEffect(() => {
    if (lastPath.current !== path) {
      lastPath.current = path;
      window.scrollTo(0, 0);
      main.current?.focus({ preventScroll: true });
    }
  }, [path]);
  const showVoice = () => setVoice(true);
  const mic = <Button className="mic-wide" disabled={!online} onClick={showVoice}><Mic aria-hidden /> Speak to AKMVV</Button>;
  return <div className="app">
    <a className="skip-link button button-primary" href="#main">Skip to content</a>
    <aside className="sidebar">
      <Link className="sidebar-brand" href="/"><strong>AKMVV</strong><span>{shop.data?.name}</span></Link>
      <Navigation path={path} />
      {mic}
    </aside>
    <div className="min-w-0">
      <span className="mobile-brand">AKMVV{shop.data ? ` / ${shop.data.name}` : ""}</span>
      <main id="main" tabIndex={-1} ref={main} className="content">
        {!online && <div className="mb-3"><Notice>{offlineMessage}</Notice></div>}
        <div className={businessBlocked ? "offline-view" : undefined} inert={businessBlocked}>
          {children(shop.data, showVoice, shop.retry)}
        </div>
      </main>
    </div>
    <div className="mobile-nav">
      <Button tone="plain" className="mic-wide" disabled={!online} onClick={showVoice}><Mic aria-hidden /> Speak to AKMVV</Button>
      <Navigation path={path} />
    </div>
    {voice && <VoiceAssistant onClose={() => setVoice(false)} />}
  </div>;
}
