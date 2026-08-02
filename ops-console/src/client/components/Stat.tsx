type Props = {
  label: string;
  value: string | number;
  tone?: "ok" | "warn" | "bad";
};

export function Stat({ label, value, tone }: Props) {
  return (
    <div className={`stat${tone ? ` ${tone}` : ""}`}>
      <span className="label">{label}</span>
      <span className="value">{value}</span>
    </div>
  );
}
