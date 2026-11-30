import { AudioLines, Ellipsis, History, House, Mic, Package, ReceiptText } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Button, Notice } from "../components/ui";
import { VoiceAssistant } from "../features/voice/VoiceAssistant";
import { UpdateNotice } from "../features/pwa/UpdateNotice";
import { usePwaUpdate } from "../features/pwa/updates";
import { useResource } from "../lib/api";
import type { RepaymentContext, Shop } from "../lib/contracts";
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

function Brand() {
  return <Link className="brand" href="/">
    <span className="brand-mark"><AudioLines aria-hidden /></span><strong>AKMVV</strong>
  </Link>;
}

export function Shell({ address, children }: {
  address: string;
  children: (voice: (context?: RepaymentContext) => void, refreshShop: () => void) => ReactNode;
}) {
  const [path] = address.split("?");
  const shop = useResource<Shop>("/shop");
  const { online, revision } = useConnection();
  const { activating } = usePwaUpdate();
  const businessBlocked = !online && path !== "/more" && path !== "/settings";
  const [voice, setVoice] = useState<{ address: string; revision: number; context?: RepaymentContext } | null>(null);
  if (voice && (!online || voice.address !== address || voice.revision !== revision)) setVoice(null);
  const main = useRef<HTMLElement>(null);
  const lastPath = useRef(path);
  useEffect(() => {
    if (lastPath.current !== path) {
      lastPath.current = path;
      window.scrollTo(0, 0);
      main.current?.focus({ preventScroll: true });
    }
  }, [path]);
  function showVoice(context?: RepaymentContext) {
    if (online) setVoice({ address, revision, context });
  }
  const mic = <Button className="mic-wide" disabled={!online} onClick={() => showVoice()}><Mic aria-hidden /> Speak to AKMVV</Button>;
  return <div className="app">
    <a className="skip-link button button-primary" href="#main">Skip to content</a>
    <aside className="sidebar" inert={activating}>
      <Brand />
      <Navigation path={path} />
      {mic}
    </aside>
    <div className="min-w-0">
      <div className="mobile-brand"><Brand /></div>
      <main id="main" tabIndex={-1} ref={main} className="content">
        <UpdateNotice settings={path === "/settings"} />
        {!online && <div className="offline-banner mb-3"><Notice>{offlineMessage}</Notice></div>}
        <div className={businessBlocked ? "offline-view" : undefined} inert={businessBlocked || activating}>
          {children(showVoice, shop.retry)}
        </div>
      </main>
    </div>
    <div className="mobile-nav" inert={activating}>
      <Button tone="plain" className="mic-wide" disabled={!online} onClick={() => showVoice()}><Mic aria-hidden /> Speak to AKMVV</Button>
      <Navigation path={path} />
    </div>
    {online && voice?.address === address && voice.revision === revision &&
      <VoiceAssistant context={voice.context} onClose={() => setVoice(null)} />}
  </div>;
}
