export default function BrandingPanel() {
  return (
    <header className="auth-masthead">
      <div className="brand-identity">
        <span className="brand-mark">
          <svg
            width="24"
            height="24"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.75"
            aria-hidden="true"
          >
            <path d="M12 6v3m2.6 2 3.4-1m-4.3 5 2.5 3m-5.9-3-2.5 3m1.6-7L6 10" />
            <circle cx="12" cy="12.5" r="3" />
            <circle cx="12" cy="4" r="1.8" />
            <circle cx="20" cy="9.5" r="1.8" />
            <circle cx="17" cy="19.5" r="1.8" />
            <circle cx="7" cy="19.5" r="1.8" />
            <circle cx="4" cy="9.5" r="1.8" />
          </svg>
        </span>
        <div>
          <p className="brand-title">TelcoCrib</p>
          <p className="brand-caption">Customer Credit Intelligence System</p>
        </div>
      </div>
      <div className="brand-organization">
        <p className="font-semibold">SLT-MOBITEL</p>
        <p className="brand-caption">Enterprise Analytics</p>
      </div>
    </header>
  );
}
