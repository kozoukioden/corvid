import { useMemo } from "react";
import { useApp } from "../lib/store";

// Decorative, GPU-cheap animated backgrounds. Pure SVG + CSS transforms
// (compositor-only), paused automatically when the window is hidden.

function grainTile(): string {
  const c = document.createElement("canvas");
  c.width = c.height = 160;
  const ctx = c.getContext("2d")!;
  const img = ctx.createImageData(160, 160);
  for (let i = 0; i < img.data.length; i += 4) {
    const v = Math.random() * 255;
    img.data[i] = img.data[i + 1] = img.data[i + 2] = v;
    img.data[i + 3] = 18;
  }
  ctx.putImageData(img, 0, 0);
  return c.toDataURL("image/png");
}

function Contours() {
  const paths = useMemo(() => {
    const out: string[] = [];
    for (let i = 0; i < 14; i++) {
      const y = 980 - i * 62;
      out.push(
        `M-80 ${y} C 220 ${y - 120}, 400 ${y + 80}, 640 ${y - 40} S 1020 ${y - 220}, 1270 ${y - 100} S 1680 ${y + 40}, 1980 ${y - 120}`,
      );
    }
    return out;
  }, []);
  return (
    <svg className="bd-contours" viewBox="0 0 1900 1100" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <g fill="none" stroke="var(--contour)" strokeWidth="1">
        {paths.map((d, i) => (
          <path key={i} d={d} />
        ))}
        {[90, 150, 215, 290].map((r) => (
          <ellipse key={r} cx="1240" cy="300" rx={r} ry={r * 0.55} />
        ))}
        {[70, 130, 200].map((r) => (
          <ellipse key={r} cx="360" cy="880" rx={r} ry={r * 0.52} />
        ))}
      </g>
    </svg>
  );
}

function Rings() {
  return (
    <svg className="bd-rings" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <defs>
        <radialGradient id="bd-sw" cx="0" cy="0" r="1">
          <stop offset="0" stopColor="var(--accent)" stopOpacity=".18" />
          <stop offset="1" stopColor="var(--accent)" stopOpacity="0" />
        </radialGradient>
      </defs>
      <g className="bd-r1" fill="none" stroke="var(--line-strong)">
        <circle cx="760" cy="400" r="170" />
        <circle cx="760" cy="400" r="280" strokeDasharray="1 7" />
      </g>
      <g className="bd-r2" fill="none" stroke="var(--line)">
        <circle cx="760" cy="400" r="390" strokeDasharray="2 12" />
        <circle cx="760" cy="400" r="520" />
      </g>
      <path className="bd-sweep" d="M760 400 L 760 -120 A 520 520 0 0 1 1128 32 Z" fill="url(#bd-sw)" />
    </svg>
  );
}

function Graticule() {
  const lines = [];
  for (let x = 0; x <= 1900; x += 95) lines.push(<line key={`x${x}`} x1={x} y1={0} x2={x} y2={1100} />);
  for (let y = 0; y <= 1100; y += 95) lines.push(<line key={`y${y}`} x1={0} y1={y} x2={1900} y2={y} />);
  return (
    <svg className="bd-graticule" viewBox="0 0 1900 1100" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <g stroke="var(--line)" strokeWidth="1">{lines}</g>
      <g className="bd-contours-light" fill="none" stroke="var(--contour)" strokeWidth="1" opacity=".5">
        {[120, 200, 290, 390].map((r) => (
          <ellipse key={r} cx="1450" cy="760" rx={r} ry={r * 0.6} />
        ))}
      </g>
    </svg>
  );
}

export function Backdrop({ active }: { active: boolean }) {
  const theme = useApp((s) => s.theme);
  const grain = useMemo(() => grainTile(), []);
  return (
    <div className={`backdrop backdrop--${theme} ${active ? "is-active" : ""}`} aria-hidden="true">
      {theme === "dossier" && <Contours />}
      {theme === "signal" && <Rings />}
      {theme === "atlas" && <Graticule />}
      <div className="bd-grain" style={{ backgroundImage: `url(${grain})` }} />
    </div>
  );
}
