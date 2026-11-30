import { CustomerEditor, CustomerLedger, Khata } from "../features/catalog/Khata";
import { Inventory, ProductDetail, ProductEditor } from "../features/catalog/Inventory";
import { Home } from "../features/dashboard/Home";
import { HistoryPage, TransactionPage } from "../features/history/History";
import { More, Settings, ShopProfile } from "../features/settings/More";
import { DraftEditor, ResumeDraft } from "../features/transactions/DraftEditor";
import type { DraftKind, RepaymentContext, Shop } from "../lib/contracts";
import { Action, Header } from "../components/ui";
import { useAddress } from "./navigation";
import { Shell } from "./Shell";

export function App() {
  const address = useAddress();
  const [path] = address.split("?");
  return <Shell address={address}>{(shop, openVoice, refreshShop) => <View key={address} path={path} address={address}
    shop={shop} openVoice={openVoice} refreshShop={refreshShop} />}</Shell>;
}

function View({ path, address, refreshShop, shop, openVoice }: {
  path: string; address: string; refreshShop: () => void; shop?: Shop; openVoice: (context?: RepaymentContext) => void;
}) {
  if (path === "/") return <Home shop={shop} openVoice={openVoice} />;
  if (path === "/inventory") return <Inventory initialLowStock={new URLSearchParams(address.split("?")[1]).get("low_stock") === "true"} />;
  if (path === "/inventory/new") return <ProductEditor />;
  if (path === "/khata") return <Khata />;
  if (path === "/khata/new") return <CustomerEditor />;
  if (path === "/history") return <HistoryPage />;
  if (path === "/purchases") return <HistoryPage category="purchase" />;
  if (path === "/expenses") return <HistoryPage category="expense" />;
  if (path === "/more") return <More />;
  if (path === "/shop") return <ShopProfile refreshShop={refreshShop} />;
  if (path === "/settings") return <Settings />;
  const form = path.match(/^\/new\/(sale|purchase|expense|credit|repayment)$/);
  if (form) {
    const parameters = new URL(address, window.location.origin).searchParams;
    const kind = form[1] as DraftKind;
    const draftId = parameters.get("draft");
    return draftId && /^[0-9a-f-]{36}$/i.test(draftId)
      ? <ResumeDraft kind={kind} draftId={draftId} editing={parameters.get("edit") === "1"} onContinueVoice={openVoice} />
      : <DraftEditor kind={kind} customerId={parameters.get("customer") ?? undefined} />;
  }
  const item = path.match(/^\/(inventory|khata|history)\/([0-9a-f-]{36})(\/edit)?$/i);
  if (item) {
    const [, section, id, edit] = item;
    if (section === "inventory") return edit ? <ProductEditor id={id} /> : <ProductDetail id={id} />;
    if (section === "khata") return edit ? <CustomerEditor id={id} /> : <CustomerLedger id={id} />;
    if (!edit) return <TransactionPage id={id} />;
  }
  return <><Header title="Page not found" /><Action to="/">Go to Home</Action></>;
}
