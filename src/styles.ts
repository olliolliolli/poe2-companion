// Палітра PoE2: темний камінь, багряно-червоні акценти, золото заголовків, кістяний текст
export const GOLD = "#d4ad62";
export const RED = "#b3221c";
export const RED_HI = "#e0362c";
export const BONE = "#e8dcc4";
export const WARN = "#e8a33a";
export const GOOD = "#8fca7a";
export const SERIF = "Fontin, 'Fontin SmallCaps', 'Trajan Pro', Georgia, 'Times New Roman', serif";
export const card: React.CSSProperties = {
  background: "linear-gradient(180deg, rgba(46,14,12,0.92), rgba(15,10,9,0.92))",
  border: "1px solid rgba(150,32,26,0.65)",
  boxShadow: "inset 0 0 18px rgba(0,0,0,0.65), 0 0 6px rgba(120,16,12,0.25)",
  borderRadius: "3px",
  padding: "10px 12px",
  margin: "4px 0",
  fontSize: "13px",
  lineHeight: 1.35,
  color: BONE,
};
export const muted: React.CSSProperties = { color: "#a39684", fontSize: "12px" };
export const dark: React.CSSProperties = {
  background: "linear-gradient(180deg, #2b1411, #160b0a)",
  border: "1px solid #5a1d18",
  borderRadius: "3px",
  color: BONE,
};
export const primary: React.CSSProperties = {
  background: `linear-gradient(180deg, ${RED}, #6a0e0b)`,
  border: `1px solid ${RED_HI}`,
  borderRadius: "3px",
  color: "#f6e7c9",
  fontWeight: 700,
  textShadow: "0 1px 2px #000",
  letterSpacing: "0.3px",
};
export const btn: React.CSSProperties = { ...dark, width: "100%", minWidth: 0, padding: "8px 10px", marginTop: "6px" };
