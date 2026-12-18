import { expect, test } from "@playwright/test";

const user = {
  bank_id: "001",
  bank_name: "Example Bank",
  email: "analyst@example.test",
  status: "active",
};
const token = "synthetic-test-token";

async function submit(
  page,
  email = "admin@telcocrib.test",
  password = "Admin@123",
) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("uses the backend for demo credentials even when a build requests mock mode", async ({
  page,
}) => {
  await page.route("**/test-api/auth/login", (route) =>
    route.fulfill({ status: 401 }),
  );
  const request = page.waitForRequest("**/test-api/auth/login");
  await submit(page);
  const login = await request;
  expect(login.method()).toBe("POST");
  expect(login.postDataJSON()).toEqual({
    email: "admin@telcocrib.test",
    password: "Admin@123",
  });
  await expect(page).toHaveURL("/login-error");
});

for (const [status, message] of [
  [400, /Check your input/],
  [403, /do not have permission/],
  [413, /too long/],
  [422, /Check your email/],
  [429, /Too many attempts/],
  [500, /temporarily unavailable/],
  [503, /temporarily unavailable/],
  [null, /Could not reach/],
]) {
  test(`shows a friendly error for ${status ?? "network failures"}`, async ({
    page,
  }) => {
    await page.route("**/test-api/auth/login", (route) =>
      status
        ? route.fulfill({ status, body: "Private server detail" })
        : route.abort("failed"),
    );
    await submit(page);
    await expect(page.getByRole("alert")).toHaveText(message);
    await expect(page).toHaveURL("/login");
    await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });
}

test("times out and allows a retry", async ({ page }) => {
  await page.route("**/test-api/auth/login", () => {});
  await submit(page);
  await expect(page.getByRole("alert")).toHaveText(/timed out/, {
    timeout: 12000,
  });
  await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
});

async function stubBearerSession(page, expiresIn = 900) {
  await page.route("**/test-api/auth/login", (route) =>
    route.fulfill({
      json: {
        success: true,
        access_token: token,
        token_type: "bearer",
        expires_in: expiresIn,
        user,
      },
    }),
  );
  await page.route("**/test-api/auth/me", (route) => {
    expect(route.request().headers()["authorization"]).toBe(`Bearer ${token}`);
    return route.fulfill({ json: user });
  });
}

for (const action of ["logout", "refresh"]) {
  test(`requires a new login after ${action}`, async ({ page }) => {
    await stubBearerSession(page);
    await submit(page, user.email);
    await expect(page.getByText(user.email)).toBeVisible();
    if (action === "logout") {
      await page.getByRole("button", { name: "Logout" }).click();
    } else {
      await page.reload();
    }
    await expect(page).toHaveURL("/login");
    await page.goto("/financial-overview");
    await expect(page).toHaveURL("/login");
  });
}

test("returns to sign-in when the bearer token expires", async ({ page }) => {
  await page.clock.install();
  await stubBearerSession(page, 30);
  await submit(page, user.email);
  await expect(page.getByText(user.email)).toBeVisible();
  await page.clock.fastForward(31000);
  await expect(page).toHaveURL("/login");
});

test("looks up an exact billing account and shows both billing periods", async ({
  page,
}) => {
  await stubBearerSession(page);
  const credit = {
    credit_score: {
      value: 48.125,
      data_status: "available",
      as_of_month: "2026-06",
    },
    credit_rank: {
      value: "B1",
      data_status: "available",
      as_of_month: "2026-06",
    },
  };
  const billingMetrics = (percentage, days) => ({
    payment_reliability_indicator: {
      pri_percentage: 92.86,
      total_recorded_payments: 752450,
      data_status: "available",
    },
    billing_volatility: {
      billing_volatility_percentage: 40.82,
      data_status: "partial",
    },
    on_time_payment_ratio: {
      otpr_percentage: percentage,
      data_status: "available",
    },
    average_payment_delay: {
      average_payment_delay_days: days,
      data_status: "available",
    },
  });
  const overview = {
    customer: { account_number: "000123", cr_number: "CR-001" },
    primary_metrics: credit,
    insights: {
      "1_year": billingMetrics(75, 2),
      "5_year": billingMetrics(80, 3),
    },
    coverage: {
      billing_as_of_month: "2026-06",
      available_billing_months: ["2026-06"],
      requested_period_months: 6,
    },
  };
  await page.route("**/test-api/customers/overview", (route) => {
    expect(route.request().headers().authorization).toBe(`Bearer ${token}`);
    const body = route.request().postDataJSON();
    expect(body.account_number).toBe("000123");
    if (!body.include_history) return route.fulfill({ json: overview });
    expect(body.period_months).toBe(60);
    return route.fulfill({
      json: {
        ...overview,
        history: [
          {
            month: "2021-12",
            billing_indicators: { on_time_payment_ratio: { value: 60 } },
          },
          {
            month: "2026-05",
            billing_indicators: { on_time_payment_ratio: { value: 0 } },
          },
          {
            month: "2026-06",
            credit,
            invoice: 752450,
            payments: 752450,
            billing_indicators: {
              on_time_payment_ratio: { value: 75, data_status: "partial" },
            },
          },
        ],
      },
    });
  });

  await submit(page, user.email);
  await expect(page.getByLabel("Search by")).toHaveCount(0);
  await page.getByLabel("Billing account number").fill("000123");
  await page.getByRole("button", { name: "Search customer" }).click();
  await expect(
    page.getByRole("region", { name: "Credit score" }),
  ).toContainText("48.125");
  await expect(page.getByRole("region", { name: "Credit rank" })).toContainText(
    "B1",
  );
  const onTime = page.getByRole("region", { name: "On-time payment ratio" });
  const delay = page.getByRole("region", { name: "Average payment delay" });
  await expect(
    onTime.getByRole("group", { name: "Last 12 months" }),
  ).toContainText("75%");
  await expect(
    onTime.getByRole("group", { name: "Last 5 years" }),
  ).toContainText("80%");
  await expect(
    delay.getByRole("group", { name: "Last 12 months" }),
  ).toContainText("2 days");
  await expect(
    delay.getByRole("group", { name: "Last 5 years" }),
  ).toContainText("3 days");
  const insights = page.getByRole("region", { name: "Customer Insights" });
  await expect(insights.getByRole("region")).toHaveCount(6);
  await expect(
    page.getByRole("heading", { name: "Billing indicators" }),
  ).toHaveCount(0);
  await expect(page.getByText("Calculation details")).toHaveCount(0);
  await expect(insights).not.toContainText("752,450");
  await page.getByRole("link", { name: "View history" }).click();
  await expect(page.getByRole("table")).toHaveCount(0);
  const creditRank = page.getByRole("region", { name: "Credit rank" });
  await expect(creditRank).toContainText("B1");
  await expect(insights.getByRole("region")).toHaveCount(6);
  await expect(
    page.getByRole("region", { name: "Invoices and payments" }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("region", { name: "Outstanding balance" }),
  ).toHaveCount(0);
  await expect(insights).not.toContainText("752,450");
  const timing = page.getByRole("region", { name: "On-time payment ratio" });
  const points = timing.getByRole("group", {
    name: /On-time payment ratio points/,
  });
  const bounds = await points.boundingBox();
  await points.hover({
    position: { x: bounds.width / 4, y: bounds.height / 2 },
  });
  await expect(timing.getByRole("status")).toContainText("May 2026");
  await expect(timing.getByRole("status")).toContainText("0%");
  await points.press("End");
  await expect(timing.getByRole("status")).toContainText("75%");
  await expect(timing.getByText("Dec ’21")).toHaveCount(0);
  await timing
    .getByLabel("On-time payment ratio date range")
    .selectOption("60");
  await expect(timing.getByText("Dec ’21")).toBeVisible();
  await expect(creditRank.getByLabel("Credit rank date range")).toHaveValue(
    "12",
  );
  await timing
    .getByRole("group", { name: /On-time payment ratio points/ })
    .focus();
  await expect(timing.getByRole("status")).toContainText("Partial coverage");
  await expect(timing.getByRole("status")).toContainText("75%");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(
    page.getByRole("heading", { name: "Historical Analysis" }),
  ).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
  await page.getByRole("link", { name: "Overview", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Credit score" }),
  ).toContainText("48.125");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
});

test("keeps credit visible when the billing request fails", async ({
  page,
}) => {
  await stubBearerSession(page);
  let failBilling;
  const billingPending = new Promise((resolve) => {
    failBilling = resolve;
  });
  await page.route("**/test-api/customers/overview", async (route) => {
    const { section } = route.request().postDataJSON();
    if (section === "credit") {
      return route.fulfill({
        json: {
          customer: { account_number: "000123" },
          primary_metrics: {
            credit_score: { value: 83.7, data_status: "available" },
            credit_rank: { value: 1, data_status: "available" },
          },
        },
      });
    }
    expect(section).toBe("billing");
    await billingPending;
    return route.fulfill({
      status: 503,
      json: { detail: "Billing data could not be queried." },
    });
  });
  await submit(page, user.email);
  await page.getByLabel("Billing account number").fill("000123");
  await page.getByRole("button", { name: "Search customer" }).click();
  await expect(
    page.getByRole("region", { name: "Credit score" }),
  ).toContainText("83.7");
  await expect(page.getByText("Loading payment indicators…")).toBeVisible();
  failBilling();
  await expect(page.getByRole("alert")).toContainText(
    "Billing data could not be queried.",
  );
  await expect(page.getByRole("region", { name: "Credit rank" })).toContainText(
    "1",
  );
});
