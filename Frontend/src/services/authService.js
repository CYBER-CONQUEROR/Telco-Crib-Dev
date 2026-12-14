import { apiClient } from "./apiClient";
import { AuthError, normalizeAuthError } from "./authErrors";

let apiSession = null;

function invalidResponse() {
  return new AuthError(
    "The sign-in service returned an unexpected response. Please try again.",
    "RESPONSE",
  );
}

async function readProfile(token) {
  const { data } = await apiClient.get("/auth/me", {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (
    typeof data?.email !== "string" ||
    !data.email ||
    typeof data.bank_id !== "string" ||
    !data.bank_id ||
    typeof data.bank_name !== "string" ||
    data.status !== "active"
  ) {
    throw invalidResponse();
  }
  return data;
}

const apiAuth = {
  async login({ email, password }) {
    const { data } = await apiClient.post("/auth/login", { email, password });
    const {
      access_token: token,
      token_type: type,
      expires_in: seconds,
    } = data ?? {};
    if (
      data?.success !== true ||
      type !== "bearer" ||
      typeof token !== "string" ||
      !token ||
      !Number.isInteger(seconds) ||
      seconds < 1 ||
      seconds > 3600
    ) {
      throw invalidResponse();
    }
    const expiresAt = Date.now() + seconds * 1000;
    const user = await readProfile(token);
    apiSession = { token, expiresAt };
    return user;
  },
  logout() {
    apiSession = null;
  },
  async me() {
    if (!apiSession || Date.now() >= apiSession.expiresAt) {
      apiSession = null;
      return null;
    }
    return readProfile(apiSession.token);
  },
};

async function request(operation, ...args) {
  try {
    const service = __MOCK_AUTH__
      ? (await import("./mockAuthService")).mockAuth
      : apiAuth;
    return await service[operation](...args);
  } catch (error) {
    throw normalizeAuthError(error);
  }
}

export const authService = {
  login: (credentials) => request("login", credentials),
  expiresAt: () => apiSession?.expiresAt,
  async authorizedRequest(config) {
    if (__MOCK_AUTH__) {
      throw new AuthError(
        "Financial lookups require a backend session.",
        "MOCK_SESSION",
      );
    }
    if (!apiSession || Date.now() >= apiSession.expiresAt) {
      throw new AuthError(
        "Your session has expired. Sign in again.",
        "UNAUTHORIZED",
      );
    }
    const { data } = await apiClient.request({
      ...config,
      headers: { Authorization: `Bearer ${apiSession.token}` },
    });
    return data;
  },
  async logout() {
    try {
      await request("logout");
    } catch (error) {
      if (error.code !== "UNAUTHORIZED") throw error;
    }
  },
  async me() {
    try {
      return await request("me");
    } catch (error) {
      if (error.code === "UNAUTHORIZED") {
        apiSession = null;
        return null;
      }
      throw error;
    }
  },
};
