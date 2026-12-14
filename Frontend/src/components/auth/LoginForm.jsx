import { zodResolver } from "@hookform/resolvers/zod";
import { Eye, EyeOff } from "lucide-react";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../hooks/useAuth";
import { loginSchema } from "../../utils/validation";
import Button from "../common/Button";
import Input from "../common/Input";

export default function LoginForm() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const inFlight = useRef(false);
  const [visible, setVisible] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  async function submit(credentials) {
    setSubmitError("");
    try {
      await login(credentials);
      navigate("/financial-overview", { replace: true });
    } catch (error) {
      if (error.code === "UNAUTHORIZED") {
        navigate("/login-error", { replace: true });
      } else {
        setSubmitError(error.message);
      }
    }
  }

  async function onSubmit(event) {
    event.preventDefault();
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      await handleSubmit(submit, () => setSubmitError(""))(event);
    } finally {
      inFlight.current = false;
    }
  }

  return (
    <form className="auth-card" onSubmit={onSubmit} noValidate>
      <Input
        id="email"
        label="Email"
        inputMode="email"
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        required
        readOnly={isSubmitting}
        error={errors.email?.message}
        {...register("email")}
      />
      <Input
        id="password"
        label="Password"
        type={visible ? "text" : "password"}
        autoComplete="current-password"
        required
        readOnly={isSubmitting}
        error={errors.password?.message}
        {...register("password")}
        action={
          <button
            className="password-action"
            type="button"
            aria-controls="password"
            aria-label={visible ? "Hide password" : "Show password"}
            onClick={() => setVisible(!visible)}
          >
            {visible ? (
              <EyeOff size={17} aria-hidden="true" />
            ) : (
              <Eye size={17} aria-hidden="true" />
            )}
          </button>
        }
      />
      {submitError && (
        <p className="field-error" role="alert">
          {submitError}
        </p>
      )}
      <Button type="submit" busy={isSubmitting}>
        {isSubmitting ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}
