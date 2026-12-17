import maplibregl, { type LngLatBoundsLike, type Map as MLMap } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef } from "react";

// OpenFreeMap vector tiles (OpenStreetMap data, no API key). Override with VITE_MAP_STYLE_URL.
const STYLE = import.meta.env.VITE_MAP_STYLE_URL ?? "https://tiles.openfreemap.org/styles/liberty";

export type MapMarker = {
  id: string;
  lat: number;
  lon: number;
  kind: "truck" | "pickup" | "delivery" | "incident" | "provider" | "home";
  color?: string;
  heading?: number | null;
  label?: string;
  title?: string;
  selected?: boolean;
  stale?: boolean;
  onClick?: () => void;
};
export type MapLine = { id: string; coords: [number, number][]; color: string; width?: number; dashed?: boolean; opacity?: number };

const ICON: Record<MapMarker["kind"], string> = {
  truck: `<svg viewBox="0 0 24 24" width="16" height="16" fill="white"><path d="M12 2 4 20l8-4 8 4z"/></svg>`,
  pickup: "P",
  delivery: "D",
  incident: "!",
  provider: `<svg viewBox="0 0 24 24" width="13" height="13" fill="white"><path d="M22 19 13 10a6 6 0 0 0-8-8l4 4-3 3-4-4a6 6 0 0 0 8 8l9 9z"/></svg>`,
  home: "",
};

function el(m: MapMarker): HTMLElement {
  const d = document.createElement("div");
  const size = m.kind === "truck" ? 30 : m.kind === "home" ? 10 : 24;
  const bg = m.color ?? { truck: "#2563eb", pickup: "#0f766e", delivery: "#7c3aed", incident: "#dc2626", provider: "#0b1220", home: "#94a3b8" }[m.kind];
  d.style.cssText = `width:${size}px;height:${size}px;border-radius:9999px;background:${bg};display:flex;align-items:center;justify-content:center;
    color:white;font:700 11px Inter,sans-serif;border:2px solid white;box-shadow:0 1px 4px rgba(0,0,0,.35);cursor:${m.onClick ? "pointer" : "default"};
    ${m.selected ? "outline:3px solid #f97316;outline-offset:2px;" : ""}${m.stale ? "opacity:.55;" : ""}`;
  d.innerHTML = ICON[m.kind];
  if (m.kind === "truck" && m.heading != null) (d.firstChild as HTMLElement | null)?.setAttribute("style", `transform:rotate(${m.heading}deg)`);
  if (m.kind === "incident") d.style.animation = "pulse 1.5s infinite";
  if (m.title) d.title = m.title;
  if (m.label) {
    const t = document.createElement("div");
    t.textContent = m.label;
    t.style.cssText = "position:absolute;top:100%;left:50%;transform:translate(-50%,3px);background:rgba(11,18,32,.85);color:white;font:600 10px Inter,sans-serif;padding:1px 5px;border-radius:4px;white-space:nowrap;";
    d.style.position = "relative";
    d.appendChild(t);
  }
  return d;
}

export function MapView({ markers = [], lines = [], fit, className, onMapClick, padRight = 0 }: {
  markers?: MapMarker[]; lines?: MapLine[]; fit?: "markers" | "lines" | [number, number][] | null; className?: string; onMapClick?: () => void; padRight?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const map = useRef<MLMap | null>(null);
  const live = useRef<Map<string, maplibregl.Marker>>(new Map());
  const clicks = useRef<Map<string, (() => void) | undefined>>(new Map());
  const ready = useRef(false);
  const fitted = useRef<string>("");
  const pending = useRef<{ markers: MapMarker[]; lines: MapLine[] }>({ markers, lines });

  useEffect(() => {
    if (!ref.current) return;
    const m = new maplibregl.Map({ container: ref.current, style: STYLE, center: [70.5, 29.5], zoom: 4.6, attributionControl: { compact: true } });
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    m.on("load", () => {
      ready.current = true;
      sync(pending.current.markers, pending.current.lines);
    });
    if (onMapClick) m.on("click", onMapClick);
    map.current = m;
    return () => {
      m.remove();
      map.current = null;
      ready.current = false;
      live.current.clear();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function sync(ms: MapMarker[], ls: MapLine[]) {
    const m = map.current;
    if (!m) return;
    const seen = new Set<string>();
    for (const mk of ms) {
      seen.add(mk.id);
      clicks.current.set(mk.id, mk.onClick);
      const fresh = el(mk);
      const existing = live.current.get(mk.id);
      if (existing) {
        // MapLibre owns the wrapper's style (positioning transform); only the inner content is swapped.
        existing.setLngLat([mk.lon, mk.lat]);
        existing.getElement().replaceChildren(fresh);
        continue;
      }
      const id = mk.id;
      const wrapper = document.createElement("div");
      wrapper.appendChild(fresh);
      wrapper.addEventListener("click", (e) => { const fn = clicks.current.get(id); if (fn) { e.stopPropagation(); fn(); } });
      live.current.set(mk.id, new maplibregl.Marker({ element: wrapper }).setLngLat([mk.lon, mk.lat]).addTo(m));
    }
    for (const [id, mk] of live.current) if (!seen.has(id)) { mk.remove(); live.current.delete(id); }
    if (!ready.current) return;
    const existing = (m.getStyle().layers ?? []).filter((l) => l.id.startsWith("rl-")).map((l) => l.id);
    for (const id of existing) { m.removeLayer(id); if (m.getSource(id)) m.removeSource(id); }
    for (const l of ls) {
      const id = `rl-${l.id}`;
      m.addSource(id, { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: l.coords.map(([a, b]) => [b, a]) } } });
      m.addLayer({ id, type: "line", source: id, layout: { "line-join": "round", "line-cap": "round" },
        paint: { "line-color": l.color, "line-width": l.width ?? 4, "line-opacity": l.opacity ?? 0.9, ...(l.dashed ? { "line-dasharray": [2, 2] } : {}) } });
    }
    const key = typeof fit === "string" ? `${fit}:${fit === "markers" ? ms.map((x) => x.id).sort().join() : ls.map((x) => x.id).join()}` : JSON.stringify(fit);
    if (fit && key !== fitted.current) {
      const pts: [number, number][] = Array.isArray(fit) ? fit : fit === "lines" ? ls.flatMap((l) => l.coords) : ms.map((x) => [x.lat, x.lon]);
      if (pts.length) {
        const b = new maplibregl.LngLatBounds();
        pts.forEach(([a, c]) => b.extend([c, a]));
        m.fitBounds(b as unknown as LngLatBoundsLike, { padding: { top: 60, bottom: 60, left: 60, right: 60 + padRight }, maxZoom: 11, duration: 600 });
        fitted.current = key;
      }
    }
  }

  useEffect(() => {
    pending.current = { markers, lines };
    sync(markers, lines);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [markers, lines, fit]);

  return <div ref={ref} className={className ?? "h-80 w-full"} />;
}
