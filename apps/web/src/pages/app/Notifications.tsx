import React, { useState } from "react";
import { LuBell } from "react-icons/lu";
import { get, post, fmtDate } from "../../lib/api";
import { Link } from "../../lib/router";
import { Badge, Button, Empty, Panel, Seg, SkeletonRows, useAsync } from "../../components/ui";

export function Notifications() {
  const [filter, setFilter] = useState<"all" | "unread">("all");
  const { data, loading, reload } = useAsync(() => get("/notifications", { unread: filter === "unread" ? 1 : undefined, limit: 200 }), [filter]);
  return <div className="page"><div className="page-head"><div><h1>Notifications</h1><p>{data?.unread ?? 0} unread</p></div>
    <div className="row"><Seg value={filter} onChange={setFilter} options={[{ id: "all", label: "All" }, { id: "unread", label: "Unread" }]} />
      <Button onClick={async () => { await post("/notifications/mark", { action: "read" }); reload(); }}>Mark all read</Button></div></div>
    <Panel flush>{loading ? <div style={{ padding: 16 }}><SkeletonRows /></div> : !data.notifications.length ? <Empty icon={<LuBell size={28} />} title="You're all caught up" /> :
      <table className="table"><tbody>{data.notifications.map((n: any) => <tr key={n.id}>
        <td style={{ width: 24 }}>{!n.read_at && <span className="dot accent" aria-label="unread" />}</td>
        <td><div style={{ fontWeight: n.read_at ? 400 : 600 }}>{n.link ? <Link to={n.link} onClick={() => post("/notifications/mark", { ids: [n.id] })}>{n.title}</Link> : n.title}</div><div className="meta">{n.body}</div></td>
        <td><Badge>{n.kind}</Badge></td><td className="meta">{fmtDate(n.created_at)}</td>
        <td><Button size="sm" variant="ghost" onClick={async () => { await post("/notifications/mark", { ids: [n.id], action: "archive" }); reload(); }}>Archive</Button></td></tr>)}</tbody></table>}</Panel></div>;
}
