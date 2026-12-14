import { AuthError } from "./authErrors";

const user = { email: "admin@telcocrib.test" };
const sessionKey = "telcocrib.mock-session";

export const mockAuth = {
  async login({ email, password }) {
    await new Promise((resolve) => setTimeout(resolve, 450));
    if (email !== user.email || password !== "Admin@123") {
      throw new AuthError("Invalid email or password.", "UNAUTHORIZED");
    }
    sessionStorage.setItem(sessionKey, "active");
    return user;
  },
  logout() {
    sessionStorage.removeItem(sessionKey);
  },
  me() {
    return sessionStorage.getItem(sessionKey) === "active" ? user : null;
  },
};
