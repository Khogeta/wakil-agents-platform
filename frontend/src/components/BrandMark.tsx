export function BrandMark({ size = "md" }: { size?: "sm" | "md" | "lg" }) {
  return (
    <img
      className={`brand-mark brand-mark-${size}`}
      src="/wakil-logo.svg"
      alt=""
      aria-hidden="true"
      draggable={false}
    />
  );
}
