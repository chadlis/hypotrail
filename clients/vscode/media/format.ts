// English number formatting from the companion's media/format.js.
(() => {
  const FORMATS = ["int", "pct0", "pct1", "pct2", "f1", "f2", "f3", "f4", "auto"];
  const group = (digits: string): string => digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");

  function increment(digits: string): string {
    const out = digits.split("");
    for (let index = out.length - 1; index >= 0; index -= 1) {
      if (out[index] !== "9") {
        out[index] = String(Number(out[index]) + 1);
        return out.join("");
      }
      out[index] = "0";
    }
    return `1${out.join("")}`;
  }

  function rounded(value: number, decimals: number): [boolean, string, string] {
    const negative = value < 0 || Object.is(value, -0);
    const [whole, fraction = ""] = Math.abs(value).toFixed(Math.min(100, decimals + 30)).split(".");
    const kept = whole + fraction.slice(0, decimals);
    const rest = fraction.slice(decimals);
    const first = rest.charAt(0);
    const odd = Number(kept.charAt(kept.length - 1)) % 2 === 1;
    const up = first > "5" || (first === "5" && (/[1-9]/.test(rest.slice(1)) || odd));
    const digits = (up ? increment(kept) : kept).padStart(decimals + 1, "0");
    return [negative, digits.slice(0, digits.length - decimals) || "0", digits.slice(digits.length - decimals)];
  }

  function fixed(value: number, decimals: number, grouping = false): string {
    if (Number.isNaN(value)) return "nan";
    if (!Number.isFinite(value)) return value > 0 ? "inf" : "-inf";
    if (Math.abs(value) >= 1e21) return String(value);
    const [negative, whole, fraction] = rounded(value, decimals);
    const digits = whole.replace(/^0+(?=\d)/, "");
    return `${negative ? "-" : ""}${grouping ? group(digits) : digits}${decimals > 0 ? "." + fraction : ""}`;
  }

  function integer(value: number): string {
    const [negative, whole] = rounded(value, 0);
    const digits = whole.replace(/^0+(?=\d)/, "");
    return `${negative && digits !== "0" ? "-" : ""}${group(digits)}`;
  }

  function number(value: unknown, format = "auto"): string {
    if (!FORMATS.includes(format)) throw new Error(`Unknown number format ${format}`);
    const numeric = Number(value);
    if (format === "int") return integer(numeric);
    if (format.startsWith("pct")) return `${fixed(100 * numeric, Number(format.slice(3)))}%`;
    if (format.startsWith("f")) return fixed(numeric, Number(format.slice(1)));
    if (Number.isInteger(numeric)) return integer(numeric);
    if (Math.abs(numeric) >= 100) return fixed(numeric, 1, true);
    return fixed(numeric, Math.abs(numeric) >= 1 ? 2 : 3);
  }

  function localTime(iso: string): string {
    const time = Date.parse(iso);
    return Number.isNaN(time) ? String(iso || "") : new Date(time).toLocaleString();
  }

  Object.assign(Hypotrail, { format: { number, FORMATS, localTime } });
})();
