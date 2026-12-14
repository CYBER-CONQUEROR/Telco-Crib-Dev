import { useNavigate } from "react-router-dom";
import Button from "../../components/common/Button";

export default function LoginErrorPage() {
  const navigate = useNavigate();
  return (
    <>
      <header className="auth-heading">
        <h1>Sign-in failed</h1>
      </header>
      <div className="auth-card">
        <p role="alert">Invalid email or password.</p>
        <Button onClick={() => navigate("/login", { replace: true })}>
          Try Again
        </Button>
      </div>
    </>
  );
}
