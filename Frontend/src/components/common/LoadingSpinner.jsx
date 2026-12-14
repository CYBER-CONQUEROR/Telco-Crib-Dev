import { LoaderCircle } from "lucide-react";

export default function LoadingSpinner() {
  return (
    <LoaderCircle
      aria-hidden="true"
      size={17}
      className="motion-safe:animate-spin"
    />
  );
}
