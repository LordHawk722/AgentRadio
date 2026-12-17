// 开发工具：把色板颜色在 OKLCH 空间内调到目标明度 L（保持色相/饱和度）。
// 用法: node tools/oklch_adjust.mjs "#hex,#hex" 0.65
const [palette, targetL, hueShiftDeg] = process.argv.slice(2);
const L = parseFloat(targetL || "0.65");
const HUE = parseFloat(hueShiftDeg || "0");

const srgbToLinear = (c) => (c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
const linearToSrgb = (c) => (c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055);

function hexToRgb(h) {
  const n = parseInt(h.replace("#", ""), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
function rgbToHex(r, g, b) {
  return "#" + [r, g, b].map((v) => Math.max(0, Math.min(255, Math.round(v * 255))).toString(16).padStart(2, "0")).join("");
}
function rgbToOklab(r, g, b) {
  const l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b;
  const m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b;
  const s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b;
  const l_ = Math.cbrt(l), m_ = Math.cbrt(m), s_ = Math.cbrt(s);
  return [
    0.2104542553 * l_ + 0.793617785 * m_ - 0.0040720468 * s_,
    1.9779984951 * l_ - 2.428592205 * m_ + 0.4505937099 * s_,
    0.0259040371 * l_ + 0.7827717662 * m_ - 0.808675766 * s_,
  ];
}
function oklabToRgb(Lv, a, b) {
  const l_ = Lv + 0.3963377774 * a + 0.2158037573 * b;
  const m_ = Lv - 0.1055613458 * a - 0.0638541728 * b;
  const s_ = Lv - 0.0894841775 * a - 1.291485548 * b;
  const l = l_ ** 3, m = m_ ** 3, s = s_ ** 3;
  const r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s;
  const g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s;
  const b2 = -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s;
  return [linearToSrgb(r), linearToSrgb(g), linearToSrgb(b2)];
}

for (const hex of palette.split(",")) {
  const [r, g, b] = hexToRgb(hex).map((v) => srgbToLinear(v / 255));
  const [oL, oa, ob] = rgbToOklab(r, g, b);
  // OKLab -> OKLCH: 先算 C 与 h，可选旋转色相
  const c = Math.hypot(oa, ob);
  let h = (Math.atan2(ob, oa) * 180) / Math.PI;
  h += HUE;
  const rad = (h * Math.PI) / 180;
  const na = c * Math.cos(rad);
  const nb = c * Math.sin(rad);
  const [nr, ng, nb2] = oklabToRgb(L, na, nb);
  const out = rgbToHex(nr, ng, nb2);
  console.log(`${hex}  L=${oL.toFixed(3)} h=${h.toFixed(1)}  ->  ${out}`);
}
