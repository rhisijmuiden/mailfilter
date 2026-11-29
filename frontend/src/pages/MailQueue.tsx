import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, RotateCw, Search, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { DataTable, type Column } from "../components/DataTable";
import { Card, ErrorText, Modal, PageHead, formatDate, useToast } from "../components/ui";
import { api, qs } from "../lib/api";
import type { Me } from "../lib/auth";
import { formatSize } from "../lib/trace";

type QueueName = "all" | "deferred" | "active" | "incoming";
type Item = {
  queue_id: string;
  queue: string;
  arrival: string | null;
  size: number | null;
  sender: string;
  recipients: { address: string; delay_reason: string | null }[];
  direction: string | null;
};
type QueueList = { items: Item[]; total: number; truncated: boolean; counts: Record<string, number>; domains: string[]; queue_available: boolean };
type Filters = { queue: QueueName; domain: string; sender: string; recipient: string; q: string };
type Bulk = { action: "delete" | "retry"; scope: "selected" | "matching" | "all_deferred" | "all"; count: number };

const QUEUES: QueueName[] = ["all", "deferred", "active", "incoming"];

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}

export default function MailQueue({ me }: { me: Me }) {
  const { t, i18n } = useTranslation();
  const [params, setParams] = useSearchParams();
  const queue = (QUEUES.includes(params.get("queue") as QueueName) ? params.get("queue") : "all") as QueueName;
  const [domain, setDomain] = useState(params.get("domain") ?? "");
  const [sender, setSender] = useState("");
  const [recipient, setRecipient] = useState("");
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState<Bulk | null>(null);
  const filters: Filters = { queue, domain, sender: useDebounced(sender), recipient: useDebounced(recipient), q: useDebounced(q) };
  const filtered = !!(filters.domain || filters.sender || filters.recipient || filters.q);

  const list = useQuery({
    queryKey: ["mail-queue", filters],
    queryFn: () => api.get<QueueList>(`/queue${qs({ ...filters, limit: 1000 })}`),
    refetchInterval: 20_000,
  });
  const items = list.data?.items;
  const counts = list.data?.counts ?? {};
  const all = Object.values(counts).reduce((a, b) => a + b, 0);
  const deferred = counts.deferred ?? 0;

  // Forget selected messages that left the queue (delivered, deleted).
  useEffect(() => {
    if (!items) return;
    const ids = new Set(items.map((i) => i.queue_id));
    setSelected((s) => {
      const next = new Set([...s].filter((id) => ids.has(id)));
      return next.size === s.size ? s : next;
    });
  }, [items]);

  const setQueue = (name: QueueName) => {
    const p = new URLSearchParams(params);
    if (name === "all") p.delete("queue");
    else p.set("queue", name);
    setParams(p, { replace: true });
  };
  const toggle = (id: string, on: boolean) =>
    setSelected((s) => {
      const next = new Set(s);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const allShown = !!items?.length && items.every((i) => selected.has(i.queue_id));
  const selectAll = (on: boolean) => setSelected(on ? new Set(items?.map((i) => i.queue_id)) : new Set());
  const clear = () => {
    setDomain("");
    setSender("");
    setRecipient("");
    setQ("");
  };

  const reason = (m: Item) => m.recipients.find((r) => r.delay_reason)?.delay_reason ?? "";
  const columns: Column<Item>[] = useMemo(() => [
    { key: "pick", label: "", always: true, width: 36, mobile: "aside",
      render: (m) => (
        <input type="checkbox" aria-label={t("queue.select_one", { id: m.queue_id })} checked={selected.has(m.queue_id)}
          onClick={(e) => e.stopPropagation()} onChange={(e) => toggle(m.queue_id, e.target.checked)} />
      ) },
    { key: "time", label: t("queue.col_since"), sort: (m) => m.arrival ?? "", nowrap: true,
      render: (m) => <span className="num">{formatDate(m.arrival, i18n.language)}</span> },
    { key: "queue", label: t("queue.col_queue"), sort: (m) => m.queue, nowrap: true,
      render: (m) => <span className={`status ${m.queue === "deferred" ? "s-warn" : "s-info"}`}>{t(`queue.q_${m.queue}`, { defaultValue: m.queue })}</span> },
    { key: "from", label: t("queue.col_from"), sort: (m) => m.sender, mobile: "title",
      render: (m) => <div className="cell-main" style={{ wordBreak: "break-all" }}>{m.sender || t("trace.empty_sender")}</div> },
    { key: "to", label: t("queue.col_to"), sort: (m) => m.recipients[0]?.address ?? "", text: (m) => m.recipients.map((r) => r.address).join(" "),
      render: (m) => <div className="cell-sub" style={{ wordBreak: "break-all" }}>→ {m.recipients.map((r) => r.address).join(", ")}</div> },
    { key: "reason", label: t("queue.col_reason"), sort: reason,
      render: (m) => <span className="reason" style={{ wordBreak: "break-word" }}>{reason(m) || "–"}</span> },
    { key: "size", label: t("trace.size"), optional: true, sort: (m) => m.size ?? 0, align: "right", nowrap: true,
      render: (m) => <span className="num">{m.size != null ? formatSize(m.size) : "–"}</span> },
    { key: "id", label: t("queue.col_id"), optional: true, sort: (m) => m.queue_id, nowrap: true,
      render: (m) => <Link className="mono" to={`/trace?id=${encodeURIComponent(m.queue_id)}`} onClick={(e) => e.stopPropagation()}>{m.queue_id}</Link> },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [t, i18n.language, selected]);

  const tools = (
    <>
      <select className="select" style={{ width: "auto" }} value={domain} onChange={(e) => setDomain(e.target.value)} aria-label={t("queue.domain")}>
        <option value="">{t("queue.all_domains")}</option>
        {(list.data?.domains ?? []).map((d) => <option key={d} value={d}>{d}</option>)}
      </select>
      <input className="input" style={{ width: 170 }} value={sender} onChange={(e) => setSender(e.target.value)} placeholder={t("queue.sender")} aria-label={t("queue.sender")} />
      <input className="input" style={{ width: 170 }} value={recipient} onChange={(e) => setRecipient(e.target.value)} placeholder={t("queue.recipient")} aria-label={t("queue.recipient")} />
      {filtered && <button type="button" className="btn small ghost" onClick={clear}><X aria-hidden /> {t("queue.clear_filters")}</button>}
    </>
  );

  const total = list.data?.total ?? 0;
  const bar = (
    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", padding: "10px 14px", borderBottom: "1px solid var(--line)" }}>
      <label className="check" style={{ margin: 0 }}>
        <input type="checkbox" checked={allShown} disabled={!items?.length} onChange={(e) => selectAll(e.target.checked)} />
        <span>{selected.size ? t("queue.selected", { count: selected.size }) : t("queue.select_all", { count: items?.length ?? 0 })}</span>
      </label>
      <span className="spacer" style={{ flex: 1 }} />
      {selected.size > 0 ? (
        <>
          <button type="button" className="btn small" onClick={() => setConfirm({ action: "retry", scope: "selected", count: selected.size })}>
            <RotateCw aria-hidden /> {t("queue.retry_selected")}
          </button>
          <button type="button" className="btn small danger" onClick={() => setConfirm({ action: "delete", scope: "selected", count: selected.size })}>
            <Trash2 aria-hidden /> {t("queue.delete_selected")}
          </button>
        </>
      ) : (filtered || queue !== "all") && total > 0 ? (
        <>
          <button type="button" className="btn small" onClick={() => setConfirm({ action: "retry", scope: "matching", count: total })}>
            <RotateCw aria-hidden /> {t("queue.retry_matching", { count: total })}
          </button>
          <button type="button" className="btn small danger" onClick={() => setConfirm({ action: "delete", scope: "matching", count: total })}>
            <Trash2 aria-hidden /> {t("queue.delete_matching", { count: total })}
          </button>
        </>
      ) : null}
    </div>
  );

  return (
    <>
      <PageHead
        title={t("queue.title")}
        sub={me.role === "admin" ? t("queue.sub") : t("queue.sub_customer")}
        actions={
          <>
            <button className="btn" onClick={() => list.refetch()}><RefreshCw /> {t("common.refresh")}</button>
            <button className="btn" disabled={!deferred} onClick={() => setConfirm({ action: "retry", scope: "all", count: deferred })}>
              <RotateCw /> {t("queue.retry_all")}
            </button>
            <button className="btn danger" disabled={!deferred} onClick={() => setConfirm({ action: "delete", scope: "all_deferred", count: deferred })}>
              <Trash2 /> {t("queue.delete_all_deferred", { count: deferred })}
            </button>
          </>
        }
      />
      {list.data && !list.data.queue_available && (
        <div className="callout warn" role="alert"><span>{t("errors.queue_unavailable")}</span></div>
      )}
      <div className="grid kpis three" style={{ marginBottom: 16 }}>
        <button type="button" className="card kpi" aria-pressed={queue === "deferred"} onClick={() => setQueue(queue === "deferred" ? "all" : "deferred")} style={{ textAlign: "left", cursor: "pointer" }}>
          <span className="label">{t("queue.kpi_deferred")}</span>
          <span className="value">{deferred}</span>
          <span className="delta">{t("queue.kpi_deferred_d")}</span>
        </button>
        <div className="card kpi">
          <span className="label">{t("queue.kpi_active")}</span>
          <span className="value">{(counts.active ?? 0) + (counts.incoming ?? 0)}</span>
          <span className="delta">{t("queue.kpi_active_d")}</span>
        </div>
        <div className="card kpi">
          <span className="label">{t("queue.kpi_total")}</span>
          <span className="value">{all}</span>
          <span className="delta"><Link to="/quarantine">{t("queue.kpi_total_d")}</Link></span>
        </div>
      </div>
      <Card flush>
        <div className="tabs" role="tablist">
          {QUEUES.map((name) => (
            <button key={name} type="button" role="tab" aria-selected={queue === name} onClick={() => setQueue(name)}>
              {t(`queue.tab_${name}`)} <span className="muted num">{name === "all" ? all : counts[name] ?? 0}</span>
            </button>
          ))}
        </div>
        {bar}
        <DataTable
          id="mail-queue"
          rows={items}
          rowKey={(m) => m.queue_id}
          loading={list.isLoading}
          columns={columns}
          defaultSort={{ key: "time", dir: 1 }}
          search={{ value: q, onChange: setQ, placeholder: t("queue.search") }}
          tools={tools}
          empty={filtered ? t("trace.no_results") : t("queue.empty")}
          onRowClick={(m) => toggle(m.queue_id, !selected.has(m.queue_id))}
          rowClass={(m) => (selected.has(m.queue_id) ? "selected" : undefined)}
          footer={list.data?.truncated ? <span className="muted">{t("queue.truncated", { shown: items?.length ?? 0, total })}</span> : undefined}
        />
      </Card>
      {confirm && (
        <ConfirmBulk bulk={confirm} filters={filters} ids={[...selected]} onClose={() => setConfirm(null)}
          onDone={() => { setSelected(new Set()); setConfirm(null); }} />
      )}
    </>
  );
}

function ConfirmBulk({ bulk, filters, ids, onClose, onDone }: { bulk: Bulk; filters: Filters; ids: string[]; onClose: () => void; onDone: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const body =
    bulk.scope === "selected" ? { ...filters, queue: "all", domain: "", sender: "", recipient: "", q: "", ids }
    : bulk.scope === "matching" ? { ...filters, all_matching: true }
    : { queue: bulk.scope === "all" ? "all" : "deferred", all_matching: true };
  const m = useMutation({
    mutationFn: () => api.post<{ action: string; requested: number; done: number }>(`/queue/${bulk.action}`, body),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["mail-queue"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      toast(t(bulk.action === "delete" ? "queue.done_delete" : "queue.done_retry", { count: r.done }), "success");
      onDone();
    },
  });
  const key = `queue.confirm_${bulk.action}_${bulk.scope}`;
  return (
    <Modal title={t(`${key}_title`, { count: bulk.count })} onClose={onClose} icon={bulk.action === "delete" ? <Trash2 /> : <RotateCw />}>
      <p style={{ marginTop: 0 }}>{t(key, { count: bulk.count })}</p>
      {bulk.scope === "matching" && (
        <p className="muted" style={{ fontSize: 12.5 }}>
          <Search size={13} aria-hidden /> {[
            filters.queue !== "all" && t(`queue.tab_${filters.queue}`),
            filters.domain, filters.sender && `${t("queue.sender")}: ${filters.sender}`,
            filters.recipient && `${t("queue.recipient")}: ${filters.recipient}`, filters.q && `“${filters.q}”`,
          ].filter(Boolean).join(" · ")}
        </p>
      )}
      {bulk.action === "delete" && <div className="callout warn"><span>{t("queue.delete_warning")}</span></div>}
      <ErrorText error={m.error} />
      <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 12 }}>
        <button className="btn" onClick={onClose}>{t("common.cancel")}</button>
        <button className={`btn ${bulk.action === "delete" ? "danger" : "primary"}`} onClick={() => m.mutate()} disabled={m.isPending}>
          {bulk.action === "delete" ? <Trash2 /> : <RotateCw />} {t(bulk.action === "delete" ? "queue.delete" : "queue.retry", { count: bulk.count })}
        </button>
      </div>
    </Modal>
  );
}
