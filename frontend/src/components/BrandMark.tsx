export function BrandMark({ size = "md" }: { size?: "sm" | "md" | "lg" }) {
  return (
    <span className={`brand-mark brand-mark-${size}`} aria-hidden="true">
      <span className="brand-mark-letter">و</span>
      <span className="brand-mark-spark" />
    </span>
  );
}
