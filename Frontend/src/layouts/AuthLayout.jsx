import { Pause, Play } from "lucide-react";
import { useState } from "react";
import { Outlet } from "react-router-dom";
import BrandingPanel from "../components/auth/BrandingPanel";
import artwork from "../assets/login-background.jpeg";

export default function AuthLayout() {
  const [motionPaused, setMotionPaused] = useState(false);
  const motionLabel = motionPaused
    ? "Resume background animation"
    : "Pause background animation";
  const MotionIcon = motionPaused ? Play : Pause;

  return (
    <div className="auth-layout">
      <div
        className="auth-backdrop"
        data-paused={motionPaused}
        aria-hidden="true"
      >
        <img className="brand-art" src={artwork} alt="" fetchPriority="high" />
      </div>
      <BrandingPanel />
      <main className="auth-main">
        <div className="auth-content">
          <Outlet />
        </div>
      </main>
      <footer className="brand-caption auth-footer">
        SLT-MOBITEL · Sri Lanka
        <button
          className="auth-motion-control"
          type="button"
          aria-label={motionLabel}
          title={motionLabel}
          onClick={() => setMotionPaused((paused) => !paused)}
        >
          <MotionIcon size={16} aria-hidden="true" />
        </button>
      </footer>
    </div>
  );
}
