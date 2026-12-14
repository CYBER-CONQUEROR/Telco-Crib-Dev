import { LockKeyhole } from "lucide-react";
import LoginForm from "../../components/auth/LoginForm";
import { useAuth } from "../../hooks/useAuth";

export default function LoginPage() {
  const { sessionError, restoreSession } = useAuth();
  return (
    <>
      <header className="auth-heading">
        <h1>Sign in</h1>
        <p>Enter your analyst credentials to continue.</p>
      </header>
      {sessionError && (
        <div className="session-notice">
          <p role="alert">{sessionError}</p>
          <button className="text-link" type="button" onClick={restoreSession}>
            Check session again
          </button>
        </div>
      )}
      <LoginForm />
      <p className="auth-notice">
        <LockKeyhole size={16} aria-hidden="true" />
        <span>
          Authorized personnel only. Access is restricted to approved
          SLT-MOBITEL and partner institution analysts.
        </span>
      </p>
    </>
  );
}
