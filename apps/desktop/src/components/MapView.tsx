import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useApp } from "../lib/store";

export interface Pin {
  id: string;
  lat: number;
  lon: number;
  label?: string;
  confidence?: number;
  radius_km?: number;
  bearing?: number | null;
  tone?: "accent" | "muted" | "ok";
}

// Keyless tiles: OpenStreetMap (dark themes darken it with a CSS filter) and Esri imagery.
const TILES = {
  osm: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
  sat: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
};

function pinIcon(p: Pin, on: boolean) {
  const conf = p.confidence ?? 0.5;
  const size = on ? 22 : 14 + Math.round(conf * 6);
  const bearing =
    p.bearing !== undefined && p.bearing !== null
      ? `<span class="mpin__cone" style="transform:rotate(${p.bearing}deg)"></span>`
      : "";
  return L.divIcon({
    className: "",
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
    html: `<span class="mpin mpin--${p.tone ?? "accent"} ${on ? "is-on" : ""}" style="width:${size}px;height:${size}px">${bearing}<span class="mpin__dot"></span></span>`,
  });
}

/** Leaflet map; dark/light basemap follows the theme, satellite on demand. */
export function MapView({
  pins,
  selected,
  onSelect,
  satellite,
  height = "100%",
}: {
  pins: Pin[];
  selected?: string | null;
  onSelect?: (id: string) => void;
  satellite?: boolean;
  height?: string | number;
}) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const base = useRef<L.TileLayer | null>(null);
  const theme = useApp((s) => s.theme);
  const [visible, setVisible] = useState(0); // bumps when the map goes from hidden (0×0) to visible

  useEffect(() => {
    if (!el.current || map.current) return;
    const m = L.map(el.current, { zoomControl: true, attributionControl: true, worldCopyJump: true, preferCanvas: true }).setView([30, 20], 2);
    map.current = m;
    layer.current = L.layerGroup().addTo(m);
    let wasHidden = el.current.clientWidth === 0;
    const ro = new ResizeObserver(() => {
      m.invalidateSize();
      const hidden = !el.current || el.current.clientWidth === 0;
      if (wasHidden && !hidden) setVisible((v) => v + 1);
      wasHidden = hidden;
    });
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      m.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    base.current?.remove();
    const url = satellite ? TILES.sat : TILES.osm;
    base.current = L.tileLayer(url, {
      maxZoom: 19,
      className: satellite ? "tiles-sat" : "tiles-osm",
      attribution: satellite ? "Esri World Imagery" : "© OpenStreetMap contributors",
    }).addTo(m);
  }, [theme, satellite]);

  useEffect(() => {
    const m = map.current;
    const g = layer.current;
    if (!m || !g) return;
    g.clearLayers();
    const acc = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#ff7a1a";
    for (const p of pins) {
      if (p.radius_km && p.radius_km > 0.02) {
        L.circle([p.lat, p.lon], {
          radius: p.radius_km * 1000,
          color: acc,
          weight: 1,
          opacity: p.id === selected ? 0.8 : 0.35,
          fillOpacity: p.id === selected ? 0.08 : 0.03,
          interactive: false,
        }).addTo(g);
      }
      const mk = L.marker([p.lat, p.lon], { icon: pinIcon(p, p.id === selected), keyboard: true, title: p.label });
      if (p.label) mk.bindTooltip(p.label, { direction: "top", offset: [0, -8] });
      mk.on("click", () => onSelect?.(p.id));
      mk.addTo(g);
    }
    if (pins.length && el.current && el.current.clientWidth > 0) {
      const sel = pins.find((p) => p.id === selected);
      if (sel) m.setView([sel.lat, sel.lon], Math.max(m.getZoom(), sel.radius_km && sel.radius_km > 2 ? 11 : 16), { animate: true });
      else if (pins.length === 1) m.setView([pins[0].lat, pins[0].lon], pins[0].radius_km && pins[0].radius_km > 2 ? 10 : 15);
      else m.fitBounds(L.latLngBounds(pins.map((p) => [p.lat, p.lon] as [number, number])).pad(0.3), { maxZoom: 15 });
    }
  }, [pins, selected, onSelect, theme, visible]);

  return <div ref={el} className="map" style={{ height }} />;
}
