export class AuthError extends Error {
  constructor(message, code) {
    super(message);
    this.name = "AuthError";
    this.code = code;
  }
}

const messages = {
  400: [
    "The server could not accept this request. Check your input and try again.",
    "BAD_REQUEST",
  ],
  401: ["Invalid email or password.", "UNAUTHORIZED"],
  403: ["You do not have permission to complete this request.", "FORBIDDEN"],
  413: [
    "The sign-in details are too long. Check your input and try again.",
    "TOO_LARGE",
  ],
  422: [
    "Check your email address and password, then try again.",
    "INVALID_INPUT",
  ],
  429: ["Too many attempts. Please wait a moment and try again.", "RATE_LIMIT"],
  500: [
    "The service is temporarily unavailable. Please try again later.",
    "SERVER",
  ],
  503: [
    "Sign-in is temporarily unavailable. Please try again later.",
    "UNAVAILABLE",
  ],
};

export function normalizeAuthError(error) {
  if (error instanceof AuthError) return error;
  if (["ECONNABORTED", "ETIMEDOUT"].includes(error?.code)) {
    return new AuthError("The request timed out. Please try again.", "TIMEOUT");
  }
  const status = error?.response?.status;
  if (messages[status]) return new AuthError(...messages[status]);
  if (error?.isAxiosError && !error.response) {
    return new AuthError(
      "Could not reach the sign-in service. Check your connection and try again.",
      "NETWORK",
    );
  }
  return new AuthError("Something went wrong. Please try again.", "UNKNOWN");
}
