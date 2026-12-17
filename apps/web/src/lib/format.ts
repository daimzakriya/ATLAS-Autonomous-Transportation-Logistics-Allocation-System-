export const money = (v: any, cur = "PKR") =>
  v === null || v === undefined ? "—" : `${cur} ${Number(v).toLocaleString("en-PK", { maximumFractionDigits: 0 })}`;
export const num = (v: any, d = 0) => (v === null || v === undefined ? "—" : Number(v).toLocaleString("en-PK", { maximumFractionDigits: d }));
export const km = (m: any) => (m === null || m === undefined ? "—" : `${Math.round(Number(m) / 1000).toLocaleString()} km`);
export const dt = (v: any) =>
  v ? new Date(v).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
export const date = (v: any) => (v ? new Date(v).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }) : "—");
export const ago = (v: any) => {
  if (!v) return "—";
  const s = (Date.now() - new Date(v).getTime()) / 1000;
  if (s < 60) return `${Math.max(0, Math.round(s))}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
};
export const label = (s: any) => (s ? String(s).replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase()) : "—");
