// Central visualisation theme. Every chart, 3D view and circuit renderer reads its colours
// from here (which reads packages/design-system/tokens.json). No library default palettes.
import tokens from "../../../../packages/design-system/tokens.json";
import { interpolateRgb } from "d3-interpolate";

export type Mode = "dark" | "light";
export interface VizTheme {
  mode: Mode; background: string; surface: string; grid: string; axis: string; text: string; textStrong: string;
  highlight: string; series: string[]; dash: string[]; markers: string[]; sequential: (t: number) => string;
  success: string; warning: string; error: string; font: string; mono: string; version: string;
}

export function vizTheme(mode: Mode): VizTheme {
  const v = (tokens as any).viz[mode];
  const ui = (tokens as any).themes[mode];
  const seq = interpolateRgb(v.sequential[0], v.sequential[1]);
  return {
    mode, background: ui.panel, surface: v.surface, grid: v.grid, axis: v.axis, text: v.text, textStrong: v.textStrong,
    highlight: v.highlight, series: v.series, dash: v.dash, markers: v.markers,
    sequential: (t: number) => seq(Math.max(0, Math.min(1, t))),
    success: ui.success, warning: ui.warning, error: ui.error,
    font: (tokens as any).typography.ui, mono: (tokens as any).typography.mono, version: (tokens as any).version,
  };
}

export function currentMode(): Mode {
  return (document.documentElement.getAttribute("data-theme") as Mode) || "dark";
}
