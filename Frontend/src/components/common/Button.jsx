import LoadingSpinner from "./LoadingSpinner";

export default function Button({
  children,
  busy = false,
  disabled = false,
  type = "button",
  ...props
}) {
  return (
    <button
      {...props}
      className="primary-button"
      type={type}
      disabled={disabled || busy}
      aria-busy={busy}
    >
      {busy && <LoadingSpinner />}
      {children}
    </button>
  );
}
